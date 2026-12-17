import { useState } from "react";
import "./App.css";
import Header from "./components/Header.jsx";
import QueryInput from "./components/QueryInput.jsx";
import AnswerPanel from "./components/AnswerPanel.jsx";
import ResultsList from "./components/ResultsList.jsx";
import SkeletonLoader from "./components/SkeletonLoader.jsx";

const API_URL = import.meta.env.VITE_API_URL || "http://localhost:8000";

async function readErrorMessage(res) {
  const contentType = res.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    try {
      const data = await res.json();
      if (typeof data?.detail === "string" && data.detail.trim()) {
        return data.detail;
      }
    } catch {
      // Fall through to status-based message.
    }
  } else {
    try {
      const text = await res.text();
      if (text.trim()) return "The server returned an unexpected response.";
    } catch {
      // Fall through to status-based message.
    }
  }
  return `Request failed (${res.status}).`;
}

function App() {
  const [situation, setSituation] = useState("");
  const [answer, setAnswer] = useState(null);
  const [citedSections, setCitedSections] = useState([]);
  const [results, setResults] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(false);
  const [llmStatus, setLlmStatus] = useState("ok");

  async function handleSubmit() {
    if (!situation.trim() || loading) return;
    setLoading(true);
    setAnswer(null);
    setCitedSections([]);
    setResults(null);
    setError(null);
    setLlmStatus("ok");

    try {
      const res = await fetch(`${API_URL}/ask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: situation.trim() }),
      });

      if (!res.ok) {
        throw new Error(await readErrorMessage(res));
      }

      const contentType = res.headers.get("content-type") || "";
      if (!contentType.includes("application/json")) {
        throw new Error("The server returned an unexpected response.");
      }

      const data = await res.json();
      setAnswer(data.answer);
      setCitedSections(Array.isArray(data.cited_sections) ? data.cited_sections : []);
      setResults(Array.isArray(data.context_sections) ? data.context_sections : []);
      setLlmStatus(data.llm_status || "ok");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <>
      <Header />
      <main>
        <QueryInput
          situation={situation}
          setSituation={setSituation}
          onSubmit={handleSubmit}
          loading={loading}
        />
        <div aria-live="polite" aria-atomic="true">
          {error && <div className="error-msg" role="alert">{error}</div>}
          {loading && <SkeletonLoader />}
          {answer && (
            <AnswerPanel
              answer={answer}
              citedSections={citedSections}
              llmStatus={llmStatus}
            />
          )}
          {results && (
            <ResultsList results={results} citedSections={citedSections} />
          )}
        </div>
      </main>
      <footer className="site-footer">
        <p>
          <strong>Scope:</strong> California Civil Code sections 1940–1954 only.
          This tool may miss relevant local rules or other California laws.
        </p>
        <p>
          <strong>Sources:</strong> Statute text is sourced from California
          Legislative Information and linked on each result card. Summaries are
          generated from retrieved sections and may be incomplete.
        </p>
        <p className="footer-meta">
          Not legal advice. For advice about your situation, contact a qualified
          California tenant attorney or local legal aid organization.
        </p>
      </footer>
    </>
  );
}

export default App;
