import "./QueryInput.css";

const EXAMPLE_PROMPTS = [
  "My landlord hasn't returned my security deposit after 45 days",
  "My heater has been broken for weeks and my landlord won't fix it",
  "My landlord wants to enter my apartment tomorrow with no notice",
  "My landlord raised my rent by 15% with no warning",
];

const MAX_LENGTH = 1500;

export default function QueryInput({
  situation,
  setSituation,
  onSubmit,
  loading,
}) {
  const trimmedLength = situation.trim().length;
  const remaining = MAX_LENGTH - situation.length;
  const canSubmit = trimmedLength > 0 && !loading;

  function handleKeyDown(e) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (canSubmit) onSubmit();
    }
  }

  return (
    <section className="input-section">
      <div className="input-label-row">
        <label className="input-label" htmlFor="situation">
          Describe your situation
        </label>
        <span className="input-count" aria-live="polite">
          {situation.length}/{MAX_LENGTH}
        </span>
      </div>
      <textarea
        id="situation"
        className="situation-input"
        placeholder="For example: My landlord hasn’t returned my security deposit after 60 days..."
        value={situation}
        onChange={(e) => setSituation(e.target.value)}
        onKeyDown={handleKeyDown}
        maxLength={MAX_LENGTH}
        rows={5}
      />
      <div className="input-footer">
        <p className="disclaimer">
          Coverage is limited to California Civil Code sections 1940–1954.
          Local ordinances or other laws may also apply. Press Shift + Enter for
          a new line.
        </p>
        <button className="submit-btn" onClick={onSubmit} disabled={!canSubmit}>
          {loading ? "Searching..." : "Find relevant sections"}
        </button>
      </div>
      {remaining < 120 && remaining >= 0 && (
        <p className="input-hint">{remaining} characters remaining.</p>
      )}
      <div className="example-prompts" aria-label="Example questions">
        <span className="examples-label">Try an example:</span>
        {EXAMPLE_PROMPTS.map((prompt) => (
          <button
            key={prompt}
            type="button"
            className="prompt-btn"
            onClick={() => setSituation(prompt)}
          >
            {prompt}
          </button>
        ))}
      </div>
    </section>
  );
}
