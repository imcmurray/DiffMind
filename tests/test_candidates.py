from pathlib import Path

from typer.testing import CliRunner

from diffmind.candidates.export import corpus_to_llm_pack
from diffmind.candidates.parse import parse_resume
from diffmind.candidates.pipeline import build_and_export, build_candidate_corpus
from diffmind.candidates.rate import rate_corpus
from diffmind.candidates.vacancy import load_vacancy, parse_vacancy_text
from diffmind.cli import app
from diffmind.sources.base import load_document

runner = CliRunner()
FIXTURES = Path(__file__).parent / "fixtures" / "resumes"
VACANCY = Path(__file__).parent / "fixtures" / "vacancies" / "vacancy_senior_python.txt"


def test_parse_text_resume():
    path = FIXTURES / "sam_chen_cv.txt"
    assert path.is_file()
    extracted = load_document(path)
    c = parse_resume(extracted)
    assert c.full_name == "Sam Chen"
    assert c.contact.emails == ["sam.chen@example.com"]
    assert any("Kubernetes" in s or s == "Kubernetes" for s in c.skills)
    assert c.experience
    assert c.education
    assert c.extraction_mode == "rules"
    assert c.confidence >= 0.5


def test_parse_docx_resume():
    path = FIXTURES / "alex_rivera_resume.docx"
    assert path.is_file()
    extracted = load_document(path)
    c = parse_resume(extracted)
    assert c.full_name == "Alex Rivera"
    assert "alex.rivera@example.com" in c.contact.emails
    assert c.source_format == "docx"
    assert any("React" in s for s in c.skills) or "React" in (c.summary or "")


def test_parse_pdf_resume():
    path = FIXTURES / "jane_doe_resume.pdf"
    assert path.is_file()
    extracted = load_document(path)
    c = parse_resume(extracted)
    assert c.full_name == "Jane Doe"
    assert "jane.doe@example.com" in c.contact.emails
    assert c.source_format == "pdf"
    assert any("Python" in s for s in c.skills)
    assert c.experience


def test_build_corpus_and_export(tmp_path: Path):
    corpus = build_candidate_corpus([FIXTURES])
    assert corpus.candidate_count == 3
    assert corpus.failed_count == 0
    names = {c.full_name for c in corpus.candidates}
    assert "Jane Doe" in names
    assert "Alex Rivera" in names
    assert "Sam Chen" in names

    pack = corpus_to_llm_pack(corpus, job_context="Need a senior Python backend engineer.")
    assert "Candidate Corpus" in pack
    assert "Jane Doe" in pack
    assert "Job / role context" in pack
    assert "Compact index" in pack

    out = tmp_path / "corpus"
    corpus2, written = build_and_export([FIXTURES], out)
    assert corpus2.candidate_count == 3
    assert (out / "corpus.json").is_file()
    assert (out / "candidates.md").is_file()
    assert (out / "llm_pack.md").is_file()
    assert (out / "by_candidate").is_dir()
    assert len(list((out / "by_candidate").glob("*.json"))) == 3
    assert "json" in written and "llm" in written


def test_cli_candidates(tmp_path: Path):
    out = tmp_path / "out"
    r = runner.invoke(
        app,
        [
            "candidates",
            str(FIXTURES),
            "--out",
            str(out),
            "--formats",
            "json,llm",
        ],
    )
    assert r.exit_code == 0, r.output
    assert "Candidate corpus" in r.output
    assert (out / "corpus.json").is_file()
    assert (out / "llm_pack.md").is_file()
    # md format not requested
    assert not (out / "candidates.md").is_file()


def test_parse_vacancy():
    assert VACANCY.is_file()
    vac = load_vacancy(VACANCY)
    assert vac.title and "Python" in vac.title
    assert vac.required_years == 5
    assert any("Python" in s for s in vac.required_skills)
    assert vac.education_requirements
    # Prefer skills include k8s/aws from preferred section
    all_skills = {s.casefold() for s in vac.required_skills + vac.preferred_skills}
    assert "python" in all_skills


def test_rate_against_vacancy():
    corpus = build_candidate_corpus(
        [FIXTURES],
        vacancy_path=VACANCY,
    )
    assert corpus.vacancy is not None
    assert len(corpus.ratings) == 3
    # Sorted by score descending
    scores = [r.overall_score for r in corpus.ratings]
    assert scores == sorted(scores, reverse=True)
    # Jane (Python backend / courts) should rank above Alex (frontend)
    by_name = {r.full_name: r for r in corpus.ratings}
    assert by_name["Jane Doe"].rank < by_name["Alex Rivera"].rank
    assert by_name["Jane Doe"].overall_score > by_name["Alex Rivera"].overall_score
    assert by_name["Jane Doe"].band in {"strong", "good", "partial"}
    # Missing skills tracked
    assert isinstance(by_name["Alex Rivera"].required_skills_missing, list)


def test_cli_candidates_with_vacancy(tmp_path: Path):
    out = tmp_path / "out"
    r = runner.invoke(
        app,
        [
            "candidates",
            str(FIXTURES / "jane_doe_resume.pdf"),
            str(FIXTURES / "alex_rivera_resume.docx"),
            str(FIXTURES / "sam_chen_cv.txt"),
            "--vacancy",
            str(VACANCY),
            "--out",
            str(out),
        ],
    )
    assert r.exit_code == 0, r.output
    assert "Rankings" in r.output or "rated=" in r.output
    assert "Top pick" in r.output
    assert (out / "rankings.md").is_file()
    assert (out / "rankings.json").is_file()
    pack = (out / "llm_pack.md").read_text(encoding="utf-8")
    assert "Offline rankings" in pack
    assert "Vacancy announcement" in pack


def test_job_text_inline_rating():
    text = (
        "Position Title: DevOps / SRE Engineer\n"
        "REQUIREMENTS\n"
        "5+ years of experience with Kubernetes, Terraform, AWS, and Linux.\n"
        "Bachelor's degree required.\n"
        "PREFERRED QUALIFICATIONS\n"
        "Go, Python, Prometheus, Grafana\n"
    )
    vac = parse_vacancy_text(text)
    assert vac.required_years == 5
    corpus = build_candidate_corpus([FIXTURES], vacancy=vac)
    by_name = {r.full_name: r for r in corpus.ratings}
    # Sam is the SRE — should beat Jane/Alex on this vacancy
    assert by_name["Sam Chen"].rank == 1
    assert by_name["Sam Chen"].overall_score >= by_name["Jane Doe"].overall_score
