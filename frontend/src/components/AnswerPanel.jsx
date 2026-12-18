import "./AnswerPanel.css";

export default function AnswerPanel({ answer, citedSections, llmStatus }) {
  return (
    <section className="answer-panel" aria-labelledby="summary-heading">
      <div className="answer-panel-header">
        <div className="answer-label-group">
          <h2 className="answer-label" id="summary-heading">Summary</h2>
          {llmStatus === "fallback" && (
            <p className="answer-status-badge">
              Summary unavailable — showing matched statutes
            </p>
          )}
        </div>
        {citedSections.length > 0 && (
          <div className="answer-citations" aria-label="Sections cited in summary">
            <span className="sr-only">Sections cited in summary:</span>
            {citedSections.map((sec) => (
              <span key={sec} className="answer-citation-badge">
                <span className="sr-only">Section </span>§ {sec}
              </span>
            ))}
          </div>
        )}
      </div>
      <p className="answer-text">{answer}</p>
      <p className="answer-footnote">
        Review the statute text below before relying on this summary.
      </p>
    </section>
  );
}
