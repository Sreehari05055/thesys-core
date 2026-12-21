import { useEffect, useState } from "react";
import type { OfflineQueryTurn, Source } from "@/lib/chatMessages";
import { cn } from "@/lib/utils";

type OfflineQueryHistoryProps = {
  turns: OfflineQueryTurn[];
  selectedIndex: number | null;
  activeSourceId?: string | null;
  loading: boolean;
  onSelect: (index: number) => void;
  onSelectSource: (index: number, source: Source) => void;
};

export function OfflineQueryHistory({
  turns,
  selectedIndex,
  activeSourceId,
  loading,
  onSelect,
  onSelectSource,
}: OfflineQueryHistoryProps) {
  const [openIndex, setOpenIndex] = useState<number | null>(null);
  const last = turns[turns.length - 1];
  const lastReady = Boolean(last && (last.sources.length > 0 || last.note));
  // Open the newest query's results as soon as they arrive.
  useEffect(() => {
    if (lastReady) setOpenIndex(last!.index);
  }, [last?.index, lastReady]);
  if (turns.length === 0 && !loading) {
    return (
      <div className="flex h-full min-h-[60vh] items-center justify-center" data-testid="state-offline-empty">
        <div className="max-w-sm text-center">
          <div className="text-[15px] font-semibold tracking-tight text-foreground">
            Search your papers
          </div>
          <div className="mt-2 text-[13px] text-muted-foreground leading-relaxed">
            Upload PDFs, then search for a claim or topic. Matching passages open in the PDF.
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="w-full" data-testid="list-offline-queries">
      <div className="mb-3 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground/75">
        Queries
      </div>
      <ul className="space-y-2">
        {turns.map((turn) => {
          const active = turn.index === selectedIndex;
          const open = openIndex === turn.index;
          return (
            <li key={turn.index} className={open ? "mb-4" : undefined}>
              <div
                className={cn(
                  "flex items-stretch rounded-lg border transition-colors",
                  active
                    ? "border-primary/30 bg-primary/8 text-foreground"
                    : "border-transparent text-foreground/75 hover:bg-accent/60 hover:text-foreground",
                )}
              >
                <button
                  type="button"
                  onClick={() => onSelect(turn.index)}
                  className="min-w-0 flex-1 px-3 py-2.5 text-left text-[13px] leading-snug break-words"
                  data-testid={`offline-query-${turn.index}`}
                >
                  {turn.query}
                </button>
                {turn.sources.length > 0 || turn.note ? (
                  <button
                    type="button"
                    onClick={() => setOpenIndex(open ? null : turn.index)}
                    className="flex w-8 shrink-0 items-center justify-center text-muted-foreground hover:text-foreground"
                    aria-expanded={open}
                    aria-label={turn.sources.length > 0 ? "Sources" : "Result"}
                    data-testid={`offline-query-${turn.index}-sources`}
                  >
                    <svg
                      width="14"
                      height="14"
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="2.5"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      aria-hidden
                    >
                      <path d="M6 9l6 6 6-6" />
                    </svg>
                  </button>
                ) : null}
              </div>
              {open && turn.note ? (
                <p className="mt-1 px-3 text-[12px] leading-snug text-muted-foreground">
                  {turn.note}
                </p>
              ) : null}
              {open && turn.sources.length > 0 ? (
                <div className="mt-2 space-y-1.5 px-1">
                  {turn.sources.map((src, sIdx) => (
                    <button
                      key={`${src.id}-${sIdx}`}
                      type="button"
                      onClick={() => onSelectSource(turn.index, src)}
                      className="flex w-full items-start gap-2 rounded-md border border-border bg-secondary/40 px-2 py-1.5 text-left hover:bg-accent"
                      data-testid={`offline-query-${turn.index}-source-${src.id}`}
                    >
                      <span
                        className={cn(
                          "source-chip source-chip--num shrink-0",
                          active && activeSourceId === src.id && "source-chip--active",
                        )}
                      >
                        {sIdx + 1}
                      </span>
                      <span className="min-w-0 text-[12px] leading-relaxed text-foreground/90 line-clamp-3">
                        {src.content}
                      </span>
                      {src.relevance && (
                        <span
                          className={cn(
                            "shrink-0 rounded-full px-2 py-0.5 text-[10px] font-semibold",
                            src.relevance === "highly_relevant"
                              ? "bg-green-500/15 text-green-500"
                              : "bg-amber-500/15 text-amber-500",
                          )}
                        >
                          {src.relevance === "highly_relevant" ? "Highly relevant" : "Relevant"}
                        </span>
                      )}
                    </button>
                  ))}
                </div>
              ) : null}
            </li>
          );
        })}
        {loading ? (
          <li className="px-3 py-2 text-[12px] text-muted-foreground" data-testid="offline-query-loading">
            Searching…
          </li>
        ) : null}
      </ul>
    </div>
  );
}
