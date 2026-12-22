import json
from unittest.mock import MagicMock, patch

from ingest.summarize import _parse_enrichment, enrich_chunks


def test_parse_enrichment_accepts_object():
    summary, questions = _parse_enrichment(
        json.dumps({"summary": "Summary.", "questions": ["Q1?", "Q2?"]})
    )
    assert summary == "Summary."
    assert questions == ["Q1?", "Q2?"]


def test_parse_enrichment_accepts_array_wrapping_object():
    summary, questions = _parse_enrichment(
        json.dumps([{"summary": "Summary.", "questions": ["Q1?"]}])
    )
    assert summary == "Summary."
    assert questions == ["Q1?"]


def test_parse_enrichment_rejects_plain_question_array():
    try:
        _parse_enrichment(json.dumps(["Q1?", "Q2?"]))
    except ValueError as e:
        assert "unexpected JSON array" in str(e)
    else:
        raise AssertionError("expected ValueError")


@patch("ingest.summarize.GROQ_API_KEY", "test-key")
@patch("ingest.summarize.Groq")
def test_enrich_chunks_retries_malformed_response(mock_groq):
    mock_client = MagicMock()
    mock_client.models.list.return_value.data = [MagicMock(id="openai/gpt-oss-120b")]
    bad = MagicMock()
    bad.choices[0].message.content = '["Q1?", "Q2?"]'
    good = MagicMock()
    good.choices[0].message.content = json.dumps(
        {"summary": "Summary.", "questions": ["Q1?", "Q2?"]}
    )
    mock_client.chat.completions.create.side_effect = [bad, good]
    mock_groq.return_value = mock_client

    chunks = [{"section_num": "1940.45", "code": "CIV", "full_text": "text"}]
    with patch("ingest.summarize.time.sleep"):
        enriched = enrich_chunks(chunks, delay_seconds=0)

    assert len(enriched) == 1
    assert enriched[0]["summary"] == "Summary."
    assert enriched[0]["questions"] == ["Q1?", "Q2?"]
    assert mock_client.chat.completions.create.call_count == 2
