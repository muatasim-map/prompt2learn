// Marketing sections, kept apart from the Studio so Studio work never loads
// or touches them.

const FEATURES = [
  ["Review before render", "Edit the script and storyboard scene by scene, then approve. Nothing renders until you say so."],
  ["Task-aware model orchestration", "A selectable model strategy—or a hybrid route—sends lesson planning, visual direction and scene construction to the model best suited to each."],
  ["Self-checking scenes", "Every scene is compiled, laid out and timed against its narration before it renders, then checked again on real frames."],
  ["Measured narration", "Voice-over is synthesized first and each scene is timed to the real speech, in five languages with captions."],
];

export function Features() {
  return (
    <section id="features" className="features">
      <h2>The technology behind every lesson</h2>
      <div className="feature-grid">
        {FEATURES.map(([title, body]) => (
          <article key={title} className="glass-card feature">
            <h3>{title}</h3>
            <p>{body}</p>
          </article>
        ))}
      </div>
    </section>
  );
}

export function Footer() {
  return (
    <footer className="footer">
      <span>P2L.ai — teaching-first animated lessons</span>
      <span>© {new Date().getFullYear()} Prompt2Learn</span>
    </footer>
  );
}
