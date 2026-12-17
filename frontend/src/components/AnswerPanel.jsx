import "./AnswerPanel.css";

export default function AnswerPanel({ answer, citedSections, llmStatus }) {
  return (
    <div className="answer-panel" role="region" aria-label="Summary">
      <div className="answer-panel-header">
        <div className="answer-label-group">
          <span className="answer-label">Summary</span>
          {llmStatus === "fallback" && (
            <span className="answer-status-badge">
              Summary unavailable — showing matched statutes
            </span>
          )}
        </div>
        {citedSections.length > 0 && (
          <div className="answer-citations" aria-label="Sections cited in summary">
            {citedSections.map((sec) => (
              <span key={sec} className="answer-citation-badge">
                § {sec}
              </span>
            ))}
          </div>
        )}
      </div>
      <p className="answer-text">{answer}</p>
      <p className="answer-footnote">
        Review the statute text below before relying on this summary.
      </p>
    </div>
  );
}
