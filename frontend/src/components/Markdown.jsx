// Small, safe Markdown renderer for Gemini text: paragraphs, "-"/"*" bullet lists, **bold**, `code`,
// [text](url) and bare URLs. Builds React elements (never raw HTML), so model output cannot inject markup.
const INLINE = /(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\(https?:\/\/[^\s)]+\)|https?:\/\/[^\s)<>"]+)/g;

function Link({ href, children }) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className="break-words text-blue-700 underline underline-offset-2 hover:text-blue-900">
      {children}<span className="sr-only"> (opens in a new tab)</span>
    </a>
  );
}

function inline(text) {
  return text.split(INLINE).filter(Boolean).map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**")) return <strong key={i}>{part.slice(2, -2)}</strong>;
    if (part.startsWith("`") && part.endsWith("`")) return <code key={i} className="font-mono text-[0.9em]">{part.slice(1, -1)}</code>;
    const md = part.match(/^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/);
    if (md) return <Link key={i} href={md[2]}>{md[1]}</Link>;
    if (/^https?:\/\//.test(part)) {
      const url = part.replace(/[.,;:]+$/, "");
      return <span key={i}><Link href={url}>{url}</Link>{part.slice(url.length)}</span>;
    }
    return part;
  });
}

export default function Markdown({ text, className = "" }) {
  const blocks = [];
  for (const raw of (text || "").split("\n")) {
    const line = raw.trim();
    const bullet = line.match(/^(?:[-*•]|\d+[.)])\s+(.*)$/);
    if (bullet) {
      const last = blocks[blocks.length - 1];
      if (last?.type === "ul") last.items.push(bullet[1]); else blocks.push({ type: "ul", items: [bullet[1]] });
    } else if (line) {
      blocks.push({ type: "p", text: line.replace(/^#{1,6}\s+/, "") });
    }
  }
  return (
    <div className={`space-y-2 text-sm leading-relaxed ${className}`}>
      {blocks.map((b, i) => (b.type === "ul"
        ? <ul key={i} className="list-disc space-y-1 pl-5">{b.items.map((t, j) => <li key={j}>{inline(t)}</li>)}</ul>
        : <p key={i}>{inline(b.text)}</p>))}
    </div>
  );
}
