import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type MouseEvent,
  type ReactNode,
} from "react";
import { BookOpen, Check, Copy, FileText, Search } from "lucide-react";
import Markdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeHighlight from "rehype-highlight";
import bash from "highlight.js/lib/languages/bash";
import json from "highlight.js/lib/languages/json";
import python from "highlight.js/lib/languages/python";
import javascript from "highlight.js/lib/languages/javascript";
import typescript from "highlight.js/lib/languages/typescript";
import yaml from "highlight.js/lib/languages/yaml";
import { toString as hastText } from "hast-util-to-string";
import { asError, getApiOrigin } from "./api";
import { ErrorBanner } from "./ErrorBanner";
import { useApp } from "./ui";
import {
  groups,
  indexMarkdown,
  readWiki,
  searchWiki,
  topics,
  type WikiPage,
} from "./wiki";
import "./docs.css";

export { topics } from "./wiki";

// Fenced shell snippets contain commands without a prompt. Use Bash's grammar.
const highlight = { languages: { bash, json, python, javascript, typescript, yaml }, aliases: { bash: ["shell", "curl"] } };

function navigateLink(
  event: MouseEvent<HTMLAnchorElement>,
  navigate: (path: string) => void,
) {
  if (
    event.button !== 0 ||
    event.ctrlKey ||
    event.metaKey ||
    event.altKey ||
    event.shiftKey
  )
    return;
  const link = event.currentTarget;
  if (
    link.hash &&
    link.pathname === location.pathname &&
    link.search === location.search
  )
    return;
  event.preventDefault();
  navigate(link.pathname + link.search + link.hash);
}

function wikiHref(href: string | undefined, slug: string) {
  if (!href || /^(?:[a-z][\w+.-]*:|\/\/|#)/i.test(href)) return undefined;
  const path = new URL(href, "https://wiki.invalid/docs/" + slug + ".md");
  const target = path.pathname.replace(/^\/docs\//, "").replace(/\.md$/, "");
  return path.pathname.startsWith("/docs/") &&
    topics.some(([id]) => id === target)
    ? "/docs/" + target + path.search + path.hash
    : undefined;
}

function CodeBlock({
  children,
  value,
  language,
}: {
  children: ReactNode;
  value: string;
  language: string;
}) {
  const [status, setStatus] = useState("");
  const code = useRef<HTMLPreElement>(null);
  async function copyCode() {
    try {
      await navigator.clipboard.writeText(value);
      setStatus("Copied");
    } catch {
      if (code.current) {
        const range = document.createRange();
        range.selectNodeContents(code.current);
        const selection = window.getSelection();
        selection?.removeAllRanges();
        selection?.addRange(range);
      }
      setStatus("Code selected. Use the copy command.");
    }
  }
  return (
    <div className="wiki-code">
      <div className="wiki-code-bar">
        <span>{language || "Code"}</span>
        <button
          type="button"
          aria-label="Copy code"
          data-kiln-action="copy-code"
          onClick={copyCode}
        >
          {status === "Copied" ? <Check size={13} /> : <Copy size={13} />} Copy
        </button>
        <span className="wiki-code-status" role="status">
          {status}
        </span>
      </div>
      <pre ref={code}>{children}</pre>
    </div>
  );
}

export function DocsArticle({
  markdown,
  navigate,
  slug = "quickstart",
  headings,
}: {
  markdown: string;
  navigate: (path: string) => void;
  slug?: string;
  headings?: WikiPage["headings"];
}) {
  const articleHeadings = useMemo(
    () => headings ?? indexMarkdown(markdown).headings,
    [headings, markdown],
  );
  const components = useMemo<Components>(() => {
    const renderers: Components = {
      a: ({ href, children, title }) => {
        const path = wikiHref(href, slug);
        return (
          <a
            href={path ?? href}
            title={title}
            onClick={path ? (e) => navigateLink(e, navigate) : undefined}
          >
            {children}
          </a>
        );
      },
      pre: ({ node, children }) => {
        const child = node?.children[0];
        const language =
          child?.type === "element" && Array.isArray(child.properties.className)
            ? child.properties.className.find((name) =>
                String(name).startsWith("language-"),
              )
            : undefined;
        return (
          <CodeBlock
            language={String(language ?? "").replace(/^language-/, "")}
            value={node ? hastText(node) : ""}
          >
            {children}
          </CodeBlock>
        );
      },
      table: ({ children }) => (
        <div
          className="wiki-table"
          tabIndex={0}
          role="region"
          aria-label="Documentation table"
        >
          <table>{children}</table>
        </div>
      ),
    };
    for (const tag of ["h1", "h2", "h3", "h4", "h5", "h6"] as const) {
      const Heading = tag;
      renderers[tag] = ({ node, children }) => {
        const id = articleHeadings.find(
          (item) => item.line === node?.position?.start.line,
        )?.id;
        return (
          <Heading id={id} tabIndex={-1}>
            {children}
          </Heading>
        );
      };
    }
    return renderers;
  }, [slug, navigate, articleHeadings]);
  return (
    <Markdown
      remarkPlugins={[remarkGfm]}
      rehypePlugins={[[rehypeHighlight, highlight]]}
      components={components}
    >
      {markdown}
    </Markdown>
  );
}

function WikiNavigation({
  slug,
  base,
  navigate,
}: {
  slug: string;
  base: string;
  navigate: (path: string) => void;
}) {
  const [query, setQuery] = useState(() =>
    typeof history === "undefined"
      ? ""
      : String(history.state?.docsQuery ?? ""),
  );
  const [corpus, setCorpus] = useState<
    { slug: string; title: string; page: WikiPage }[] | null
  >(null);
  const [retry, setRetry] = useState(0);
  const searching = Boolean(query.trim());
  useEffect(() => {
    if (!searching) return;
    let live = true;
    Promise.allSettled(
      topics.map(async ([id, title]) => ({
        slug: id,
        title,
        page: await readWiki(base + "/docs/" + id + ".md"),
      })),
    ).then((results) => {
      if (live)
        setCorpus(
          results.flatMap((item) =>
            item.status === "fulfilled" ? [item.value] : [],
          ),
        );
    });
    return () => {
      live = false;
    };
  }, [searching, base, retry]);
  const hits = useMemo(() => searchWiki(corpus ?? [], query), [corpus, query]);
  function changeQuery(value: string) {
    setQuery(value);
    history.replaceState({ ...history.state, docsQuery: value }, "");
  }
  return (
    <nav className="docs-nav" aria-label="Documentation pages">
      <h2>
        <BookOpen size={16} aria-hidden="true" /> Documentation
      </h2>
      <label className="wiki-search">
        <Search size={15} aria-hidden="true" />
        <input
          type="search"
          aria-label="Search documentation"
          placeholder="Search documentation"
          data-kiln-action="search-docs"
          value={query}
          onChange={(e) => changeQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Escape") changeQuery("");
          }}
        />
      </label>
      {searching ? (
        <>
          <p className="wiki-results-count" role="status">
            {!corpus
              ? "Searching documentation…"
              : hits.length
                ? hits.length +
                  (hits.length === 1 ? " matching page" : " matching pages")
                : "No matching pages."}
          </p>
          {corpus && corpus.length !== topics.length && (
            <div className="wiki-search-error">
              Some pages could not be searched.{" "}
              <button type="button" onClick={() => setRetry((v) => v + 1)}>
                Retry search
              </button>
            </div>
          )}
          <ul className="wiki-results">
            {hits.map((hit) => (
              <li key={hit.slug}>
                <a
                  href={
                    "/docs/" +
                    hit.slug +
                    (hit.id ? "#" + encodeURIComponent(hit.id) : "")
                  }
                  data-kiln-action="open-doc-search-result"
                  data-kiln-entity={hit.slug}
                  onClick={(e) => navigateLink(e, navigate)}
                >
                  <strong>{hit.title}</strong>
                  <small>{hit.snippet}</small>
                </a>
              </li>
            ))}
          </ul>
        </>
      ) : (
        groups.map((group) => (
          <section key={group.name} aria-label={group.name}>
            <h3>{group.name}</h3>
            <ul>
              {group.pages.map(([id, label]) => (
                <li key={id}>
                  <a
                    href={"/docs/" + id}
                    aria-current={id === slug ? "page" : undefined}
                    data-kiln-action="open-doc-page"
                    aria-label={label}
                    data-kiln-entity={id}
                    onClick={(e) => navigateLink(e, navigate)}
                  >
                    {label}
                  </a>
                </li>
              ))}
            </ul>
          </section>
        ))
      )}
    </nav>
  );
}

export default function Docs({ slug }: { slug: string }) {
  const { navigate } = useApp();
  const topic = topics.find(([id]) => id === slug);
  const base = getApiOrigin().replace(/\/$/, "");
  const url = topic ? base + "/docs/" + slug + ".md" : null;
  const [page, setPage] = useState<WikiPage | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [retry, setRetry] = useState(0);
  const [copyStatus, setCopyStatus] = useState("");
  const [hash, setHash] = useState(() =>
    typeof location === "undefined" ? "" : location.hash,
  );
  const article = useRef<HTMLElement>(null);
  useEffect(() => {
    const original = document.title;
    document.title = (topic?.[1] ?? "Page not found") + " · Open Kiln Docs";
    return () => {
      document.title = original;
    };
  }, [topic]);
  useEffect(() => {
    if (!url) return;
    let live = true;
    setPage(null);
    setError(null);
    setCopyStatus("");
    readWiki(url).then(
      (result) => {
        if (live) setPage(result);
      },
      (err) => {
        if (live) setError(asError(err));
      },
    );
    return () => {
      live = false;
    };
  }, [url, retry]);
  useEffect(() => {
    function changed() {
      setHash(location.hash);
    }
    window.addEventListener("hashchange", changed);
    return () => window.removeEventListener("hashchange", changed);
  }, []);
  useEffect(() => {
    if (!page) return;
    let id = "";
    try {
      id = decodeURIComponent(hash.slice(1));
    } catch {
      return;
    }
    const target = id
      ? article.current?.querySelector<HTMLElement>("#" + CSS.escape(id))
      : null;
    if (target) {
      target.scrollIntoView();
      target.focus({ preventScroll: true });
    } else if (document.activeElement === document.body)
      article.current?.focus({ preventScroll: true });
  }, [page, hash]);
  async function copyPage() {
    if (!page) return;
    try {
      await navigator.clipboard.writeText(page.source);
      setCopyStatus("Markdown copied.");
    } catch {
      setCopyStatus(
        "Clipboard unavailable. Open the Markdown source to copy it.",
      );
    }
  }
  const toc =
    page?.headings.filter((h) => h.depth === 2 || h.depth === 3) ?? [];
  return (
    <div className="docs-layout">
      <WikiNavigation slug={slug} base={base} navigate={navigate} />
      {toc.length > 0 && (
        <nav className="wiki-toc" aria-label="On this page">
          <h2>On this page</h2>
          <ol>
            {toc.map((h) => (
              <li key={h.id} data-depth={h.depth}>
                <a
                  href={"#" + encodeURIComponent(h.id)}
                  aria-current={
                    hash === "#" + encodeURIComponent(h.id)
                      ? "location"
                      : undefined
                  }
                  data-kiln-action="open-doc-section"
                >
                  {h.title}
                </a>
              </li>
            ))}
          </ol>
        </nav>
      )}
      <div className="docs-page">
        {topic && url ? (
          <>
            <div className="docs-actions">
              <a href={url} data-kiln-action="read-raw-markdown">
                <FileText size={14} aria-hidden="true" /> Markdown source
              </a>
              <button
                type="button"
                className="button"
                data-kiln-action="copy-markdown"
                disabled={!page}
                onClick={copyPage}
              >
                <Copy size={14} aria-hidden="true" /> Copy page as Markdown
              </button>
              <span role="status">{copyStatus}</span>
            </div>
            {error ? (
              <ErrorBanner error={error}>
                <button
                  type="button"
                  className="button"
                  data-kiln-action="retry-docs"
                  onClick={() => setRetry((n) => n + 1)}
                >
                  Retry
                </button>
              </ErrorBanner>
            ) : page ? (
              <article
                ref={article}
                className="docs-article"
                tabIndex={-1}
                aria-label={topic[1]}
              >
                <DocsArticle
                  markdown={page.source}
                  headings={page.headings}
                  slug={slug}
                  navigate={navigate}
                />
              </article>
            ) : (
              <p role="status">Loading documentation…</p>
            )}
          </>
        ) : (
          <article className="docs-article">
            <h1>Page not found</h1>
            <p>Choose a page from the documentation index.</p>
          </article>
        )}
      </div>
    </div>
  );
}
