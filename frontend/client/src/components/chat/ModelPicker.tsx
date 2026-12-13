import { useState } from "react";
import * as Popover from "@radix-ui/react-popover";
import { cn } from "@/lib/utils";

type Panel = "root" | "model" | "effort";

type ModelPickerProps = {
  models: string[];
  efforts: string[];
  model: string;
  effort: string;
  onModelChange: (model: string) => void;
  onEffortChange: (effort: string) => void;
  /** Model list stays visible but cannot be changed. Effort still can. */
  modelLocked?: boolean;
  disabled?: boolean;
};

const POPOVER_CONTENT_CLASS =
  "z-50 min-w-[12.5rem] rounded-lg p-1 outline-none rag-popover-content";

const ROW_CLASS =
  "flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-left text-[12px] font-medium transition-colors";

function effortLabel(effort: string) {
  return effort.charAt(0).toUpperCase() + effort.slice(1);
}

export function ModelPicker({
  models,
  efforts,
  model,
  effort,
  onModelChange,
  onEffortChange,
  modelLocked = false,
  disabled = false,
}: ModelPickerProps) {
  const [open, setOpen] = useState(false);
  const [panel, setPanel] = useState<Panel>("root");
  const selected = models.includes(model) ? model : models[0];
  const selectedEffort = effort;

  const close = () => {
    setOpen(false);
    setPanel("root");
  };

  const pickModel = (next: string) => {
    onModelChange(next);
    close();
  };

  const pickEffort = (next: string) => {
    onEffortChange(next);
    close();
  };

  return (
    <Popover.Root
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) setPanel("root");
      }}
    >
      <Popover.Trigger asChild>
        <button
          type="button"
          disabled={disabled}
          className={cn(
            "inline-flex max-w-[9rem] min-w-0 items-center gap-1 rounded-md border border-border bg-transparent px-2 py-1 text-[11px] font-medium text-muted-foreground transition-colors",
            "hover:bg-accent hover:text-foreground",
            "disabled:cursor-not-allowed disabled:opacity-50",
          )}
          data-testid="button-chat-model-trigger"
          aria-label={`Chat model: ${selected}, reasoning effort: ${effortLabel(selectedEffort)}`}
        >
          <span className="min-w-0 truncate">
            {selected}
            <span className="px-1 opacity-40">·</span>
            {effortLabel(selectedEffort)}
          </span>
          <svg
            width="10"
            height="10"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.5"
            strokeLinecap="round"
            strokeLinejoin="round"
            className="shrink-0 opacity-60"
            aria-hidden
          >
            <path d="M6 9l6 6 6-6" />
          </svg>
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          className={POPOVER_CONTENT_CLASS}
          side="top"
          align="start"
          sideOffset={6}
          data-testid="popover-chat-model"
        >
          {panel === "root" ? (
            <>
              <SubmenuRow
                label="Model"
                value={selected}
                testId="button-chat-model-menu"
                onClick={() => setPanel("model")}
              />
              <SubmenuRow
                label="Effort"
                value={effortLabel(selectedEffort)}
                testId="button-chat-effort-menu"
                onClick={() => setPanel("effort")}
              />
            </>
          ) : null}
          {panel === "model" ? (
            <>
              <BackRow label="Model" onClick={() => setPanel("root")} />
              {models.map((name) => {
                const active = name === selected;
                const locked = modelLocked && !active;
                return (
                  <button
                    key={name}
                    type="button"
                    disabled={locked}
                    onClick={() => pickModel(name)}
                    className={cn(
                      ROW_CLASS,
                      "whitespace-nowrap",
                      active
                        ? "bg-primary/12 text-primary"
                        : "text-muted-foreground hover:bg-accent hover:text-foreground",
                      locked && "cursor-not-allowed opacity-40 hover:bg-transparent hover:text-muted-foreground",
                    )}
                    data-testid={`button-chat-model-${name}`}
                  >
                    {name}
                  </button>
                );
              })}
            </>
          ) : null}
          {panel === "effort" ? (
            <>
              <BackRow label="Effort" onClick={() => setPanel("root")} />
              {efforts.map((name) => {
                const active = name === selectedEffort;
                return (
                  <button
                    key={name}
                    type="button"
                    onClick={() => pickEffort(name)}
                    className={cn(
                      ROW_CLASS,
                      active
                        ? "bg-primary/12 text-primary"
                        : "text-muted-foreground hover:bg-accent hover:text-foreground",
                    )}
                    data-testid={`button-chat-effort-${name}`}
                  >
                    {effortLabel(name)}
                  </button>
                );
              })}
            </>
          ) : null}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

function SubmenuRow({
  label,
  value,
  onClick,
  testId,
}: {
  label: string;
  value: string;
  onClick: () => void;
  testId: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(ROW_CLASS, "group text-foreground hover:bg-accent hover:text-foreground")}
      data-testid={testId}
    >
      <span>{label}</span>
      <span className="ml-auto truncate pl-3 text-muted-foreground group-hover:text-foreground">{value}</span>
      <svg
        width="10"
        height="10"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2.5"
        strokeLinecap="round"
        strokeLinejoin="round"
        className="shrink-0 opacity-60"
        aria-hidden
      >
        <path d="M9 6l6 6-6 6" />
      </svg>
    </button>
  );
}

function BackRow({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(ROW_CLASS, "text-muted-foreground hover:bg-accent hover:text-foreground")}
      data-testid={`button-chat-${label.toLowerCase()}-back`}
    >
      <svg
        width="10"
        height="10"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2.5"
        strokeLinecap="round"
        strokeLinejoin="round"
        className="shrink-0 opacity-60"
        aria-hidden
      >
        <path d="M15 6l-6 6 6 6" />
      </svg>
      <span>{label}</span>
    </button>
  );
}
