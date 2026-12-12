import Markdown from "react-markdown";

export function Report({ markdown }: { markdown: string | null }) {
  if (!markdown) return <p className="muted">The report is written when the incident closes.</p>;
  return <article className="report" data-testid="report"><Markdown>{markdown}</Markdown></article>;
}
