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
  error,
}) {
  const trimmedLength = situation.trim().length;
  const remaining = MAX_LENGTH - situation.length;
  const canSubmit = trimmedLength > 0 && !loading;

  function handleSubmit(e) {
    e.preventDefault();
    if (canSubmit) onSubmit();
  }

  return (
    <section className="input-section" aria-labelledby="situation-label">
      <form className="query-form" onSubmit={handleSubmit}>
        <div className="input-label-row">
          <label className="input-label" id="situation-label" htmlFor="situation">
            Describe your situation
          </label>
          <span className="input-count">
            {situation.length}/{MAX_LENGTH}
          </span>
        </div>
        <textarea
          id="situation"
          name="situation"
          className="situation-input"
          placeholder="For example: My landlord hasn’t returned my security deposit after 60 days..."
          value={situation}
          onChange={(e) => setSituation(e.target.value)}
          maxLength={MAX_LENGTH}
          rows={5}
          aria-describedby={`situation-help situation-limit${error ? " query-error" : ""}`}
          aria-invalid={Boolean(error)}
        />
        <div className="input-footer">
          <p className="disclaimer" id="situation-help">
            Coverage is limited to California Civil Code sections 1940–1954.
            Local ordinances or other laws may also apply.
          </p>
          <button className="submit-btn" type="submit" disabled={!canSubmit}>
            {loading ? "Searching..." : "Find relevant sections"}
          </button>
        </div>
        <p className="input-hint" id="situation-limit">
          {remaining < 120 && remaining >= 0
            ? `${remaining} characters remaining.`
            : `Up to ${MAX_LENGTH} characters.`} Press Enter for a new line.
        </p>
      </form>
      <div className="example-prompts">
        <p className="examples-label" id="examples-label">
          Try an example:
        </p>
        <div className="example-prompt-list" aria-labelledby="examples-label">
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
      </div>
    </section>
  );
}
