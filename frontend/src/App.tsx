import { useEffect, useState } from "react";
import { GenerateForm, DEFAULT_VALUES, toRequest, type FormValues } from "./features/generate/GenerateForm";
import { RecentLessons } from "./features/history/RecentLessons";
import { ProgressPanel } from "./features/progress/ProgressPanel";
import { ReviewEditor } from "./features/review/ReviewEditor";
import { wordsPerSecond } from "./features/review/scenes";
import { ResultPanel, SceneRecovery } from "./features/result/ResultPanel";
import { Features, Footer } from "./landing/Landing";
import { useStudio } from "./state/useStudio";

function useTheme() {
  const [theme, setTheme] = useState<"dark" | "light">(
    () => (document.documentElement.dataset.theme === "light" ? "light" : "dark"),
  );
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem("p2l-theme", theme);
    } catch {
      /* storage disabled */
    }
  }, [theme]);
  return [theme, () => setTheme((t) => (t === "dark" ? "light" : "dark"))] as const;
}

export default function App() {
  const [theme, toggleTheme] = useTheme();
  const [form, setForm] = useState<FormValues>(DEFAULT_VALUES);
  const { state, generate, approve, cancel, retryJob, retryScene, clearLogs } = useStudio();
  const wps = wordsPerSecond(form.language, form.ttsProvider, form.rate);
  const busy = state.phase === "running" || state.phase === "review";

  return (
    <div className="page">
      <div className="aurora" aria-hidden="true" />
      <header className="nav">
        <a className="brand" href="#studio"><span className="brand-mark">▶</span> P2L<span>.ai</span> <small>PROMPT2LEARN</small></a>
        <nav>
          <a href="#studio">Studio</a>
          <a href="#features">Technology</a>
          <button id="theme-toggle" type="button" className="icon-btn"
            aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`} onClick={toggleTheme}>
            {theme === "dark" ? "☾" : "☀"}
          </button>
        </nav>
      </header>

      <main id="studio">
        <section className="hero">
          <h1>Prompt to learn.<br /><span className="grad">Everything. Anything.</span></h1>
          <p>Turn a question, topic, or complex idea into a clear animated lesson. Review the plan before it renders.</p>
        </section>

        <GenerateForm values={form} onChange={setForm} busy={busy} onSubmit={() => generate(toRequest(form))} />

        {state.phase !== "running" && state.phase !== "review" ? <RecentLessons refreshKey={state.phase} /> : null}

        {state.error ? (
          <section id="generation-error" className="glass-card error" role="alert">
            <h3>{state.error.title}</h3>
            <p>{state.error.message}</p>
            <p className="field-help">{state.error.help}</p>
            {state.canRetryJob ? (
              <button id="retry-failed-btn" type="button" className="btn-secondary" onClick={retryJob}>Retry and reuse finished work</button>
            ) : null}
          </section>
        ) : null}

        {state.phase === "cancelled" ? (
          <section id="job-cancelled" className="glass-card" role="status">
            <h3>Job cancelled</h3>
            <p className="field-help">Finished scenes and narration are kept. Retry continues from where it stopped.</p>
            {state.canRetryJob ? (
              <button id="retry-cancelled-btn" type="button" className="btn-secondary" onClick={retryJob}>Retry and reuse finished work</button>
            ) : null}
          </section>
        ) : null}

        {state.phase !== "idle" || state.logs.length ? (
          <ProgressPanel progress={state.progress} logs={state.logs} reconnecting={state.reconnecting}
            startedAt={state.startedAt} done={state.phase === "completed"} failed={state.phase === "failed"}
            cancelled={state.phase === "cancelled"} cancelling={state.cancelling}
            onCancel={state.phase === "running" ? cancel : undefined} onClearLogs={clearLogs} />
        ) : null}

        {state.phase === "review" && state.reviewScenes ? (
          <ReviewEditor initial={state.reviewScenes} wps={wps} targetSeconds={parseInt(form.duration, 10)} onApprove={approve} onCancel={cancel} />
        ) : null}

        {state.phase === "completed" || state.phase === "failed" ? (
          <SceneRecovery metadata={state.metadata} onRetry={retryScene} />
        ) : null}

        {state.phase === "completed" && state.videoUrl ? (
          <ResultPanel videoUrl={state.videoUrl} metadata={state.metadata} />
        ) : null}
      </main>

      <Features />
      <Footer />
    </div>
  );
}
