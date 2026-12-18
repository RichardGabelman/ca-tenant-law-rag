import { useState } from "react";
import ResultCard from "./ResultCard";
import "./ResultsList.css";

export default function ResultsList({ results, citedSections }) {
  const [viewMode, setViewMode] = useState("summary");
  const citedSet = new Set(citedSections);

  return (
    <section className="results-section" aria-labelledby="results-heading">
      <div className="results-header">
        <div>
          <h2 className="results-title" id="results-heading">Relevant statute sections</h2>
          <p className="results-count">
            Showing {results.length} section{results.length !== 1 ? "s" : ""} from
            California Civil Code §§ 1940–1954.
          </p>
        </div>
        <div className="toggle-group" role="group" aria-label="Text view">
          <button
            type="button"
            className={`toggle-btn ${viewMode === "summary" ? "active" : ""}`}
            aria-pressed={viewMode === "summary"}
            onClick={() => setViewMode("summary")}
          >
            Summary
          </button>
          <button
            type="button"
            className={`toggle-btn ${viewMode === "raw" ? "active" : ""}`}
            aria-pressed={viewMode === "raw"}
            onClick={() => setViewMode("raw")}
          >
            Statute text
          </button>
        </div>
      </div>
      {results.length === 0 ? (
        <p className="no-results">
          No matching sections to show. Try a different question or add more
          details.
        </p>
      ) : (
        <div className="results-list">
          {results.map((result) => (
            <ResultCard
              key={result.section_num}
              result={result}
              viewMode={viewMode}
              cited={citedSet.has(result.section_num)}
            />
          ))}
        </div>
      )}
    </section>
  );
}
