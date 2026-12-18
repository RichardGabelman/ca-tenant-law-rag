import { useState } from "react";
import "./ResultCard.css";

const PREVIEW_SIZE = 550;

export default function ResultCard({ result, viewMode, cited }) {
  const [expanded, setExpanded] = useState(false);

  const isSummary = viewMode === "summary";
  const displayText = isSummary ? result.summary : result.raw_text;
  const preview = displayText.slice(0, PREVIEW_SIZE);
  const isLong = displayText.length > PREVIEW_SIZE;
  const score = Math.round((result.score ?? 0) * 100);

  return (
    <article className={`result-card ${cited ? "result-card--cited" : ""}`}>
      <div className="card-header">
        <div className="card-header-left">
          <h3 className="section-badge">
            <span className="sr-only">Section </span>
            <span aria-hidden="true">§</span>
            <span className="section-num">{result.section_num}</span>
          </h3>
          {cited && <p className="cited-badge">Cited in summary</p>}
          <p className="score-badge">
            <span className="sr-only">Retrieval relevance: </span>
            Relevance {score}%
          </p>
        </div>
        <a
          href={result.citation_url}
          className="citation-link"
          target="_blank"
          rel="noopener noreferrer"
          aria-label={`View Civil Code section ${result.section_num} on leginfo.legislature.ca.gov (opens in new tab)`}
          title={result.citation_url}
        >
          Official text <span aria-hidden="true">↗</span>
          <span className="sr-only">(opens in new tab)</span>
        </a>
      </div>
      <div className="card-body">
        <p className={isSummary ? "summary-text" : "raw-text"}>
          {expanded || !isLong ? displayText : `${preview}...`}
        </p>
        {isLong && (
          <button
            type="button"
            className="expand-btn"
            onClick={() => setExpanded((e) => !e)}
            aria-expanded={expanded}
            aria-label={
              expanded
                ? `Show less of § ${result.section_num}`
                : `Show full text for § ${result.section_num}`
            }
          >
            {expanded ? "Show less" : "Show more"}
          </button>
        )}
      </div>
    </article>
  );
}
