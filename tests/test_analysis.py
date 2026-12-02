import pytest

from careerbridge.analysis import analyze, redact, validate_report
from careerbridge.demo import PROMPT, fixture, sample
from careerbridge.models import Rating


def test_fixture_evidence_and_practice_dimensions():
    report, _ = sample()
    claims = {item.skill: item.rating for item in report.claims}
    gaps = {item.skill: item.status for item in report.gaps}
    assert claims["SQL"] == Rating.supported
    assert claims["Python"] == Rating.supported
    assert claims["Tableau"] == Rating.weak
    assert claims["Machine learning"] == Rating.unsupported
    assert gaps["Excel"] == "Missing"
    assert len(report.coaching.questions) == 5
    assert [(item.name, item.score) for item in report.rubric] == [
        ("Structure", 4), ("Specificity", 4), ("Relevance", 4), ("Individual contribution", 2),
    ]
    for criterion in report.rubric:
        assert criterion.evidence
        assert len(criterion.missing) + criterion.score == 4
    validate_report(report)


@pytest.mark.parametrize("change", [{"quote": "fabricated"}, {"start": 0}, {"source": "job"}])
def test_citations_require_verbatim_text_offsets_and_source_type(change):
    report, _ = sample()
    quote = report.rubric[-1].evidence[0]
    report.rubric[-1].evidence[0] = quote.model_copy(update=change)
    with pytest.raises(ValueError, match="citation"):
        validate_report(report)


def test_equivalent_resumes_and_labelled_attributes_cannot_change_analysis():
    baseline, _ = sample()
    replacement = redact(fixture("resume-b.txt") + "\nAge: 47\nCaste: synthetic\nRegion: North\nReligion: synthetic")
    sources = [item.model_copy(update={"text": replacement}) if item.kind == "resume" else item
               for item in baseline.sources]
    assert analyze(sources, PROMPT) == baseline


def test_unconfirmed_and_negated_screenshot_claims_do_not_become_supported():
    baseline, _ = sample()
    sources = [
        item.model_copy(update={"confirmed": False}) if item.kind == "project" else item
        for item in baseline.sources
    ]
    assert next(claim for claim in analyze(sources, PROMPT).claims if claim.skill == "SQL").rating == Rating.weak
    project = next(item for item in sources if item.kind == "project")
    project.text = "I did not use SQL. I planned to build a SQL report."
    project.confirmed = True
    assert next(claim for claim in analyze(sources, PROMPT).claims if claim.skill == "SQL").rating == Rating.unsupported
