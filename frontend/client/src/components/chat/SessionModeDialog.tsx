type SessionModeDialogProps = {
  open: boolean;
  creating: boolean;
  onClose: () => void;
  onChoose: (reasoning: boolean) => void;
};

export function SessionModeDialog({
  open,
  creating,
  onClose,
  onChoose,
}: SessionModeDialogProps) {
  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/55 backdrop-blur-sm p-4"
      onClick={() => {
        if (!creating) onClose();
      }}
      role="presentation"
      data-testid="session-mode-dialog-backdrop"
    >
      <div
        role="dialog"
        aria-labelledby="session-mode-dialog-title"
        aria-describedby="session-mode-dialog-description"
        aria-busy={creating}
        className="w-full max-w-sm rounded-xl border border-border bg-card p-6 shadow-2xl animate-in fade-in zoom-in-95 duration-150"
        onClick={(e) => e.stopPropagation()}
        data-testid="session-mode-dialog"
      >
        <h3 id="session-mode-dialog-title" className="text-[15px] font-semibold text-foreground">
          New session
        </h3>
        <p
          id="session-mode-dialog-description"
          className="mt-2 text-[13px] text-muted-foreground leading-relaxed"
        >
          Reasoning writes an answer. Non-reasoning highlights matching passages without a written answer.
        </p>
        <div className="mt-5 flex flex-col gap-2">
          <button
            type="button"
            disabled={creating}
            onClick={() => onChoose(true)}
            className="rounded-md border border-primary/25 bg-primary/8 px-4 py-2.5 text-left text-[13px] font-medium text-primary hover:bg-primary/14 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            data-testid="button-session-mode-ai"
          >
            <div className="font-semibold">Reasoning</div>
            <div className="mt-0.5 text-[12px] font-normal text-primary/80">
              Chat, summarize, and cite with the model.
            </div>
          </button>
          <button
            type="button"
            disabled={creating}
            onClick={() => onChoose(false)}
            className="rounded-md border border-border px-4 py-2.5 text-left text-[13px] font-medium text-foreground hover:bg-accent transition-colors disabled:opacity-50"
            data-testid="button-session-mode-offline"
          >
            <div className="font-semibold">Non-reasoning</div>
            <div className="mt-0.5 text-[12px] font-normal text-muted-foreground">
              Locate and highlight passages. No written answer.
            </div>
          </button>
          <button
            type="button"
            disabled={creating}
            onClick={onClose}
            className="mt-1 rounded-md px-4 py-2 text-[13px] font-medium text-muted-foreground hover:bg-accent hover:text-foreground transition-colors"
            data-testid="button-session-mode-cancel"
          >
            Cancel
          </button>
        </div>
      </div>
    </div>
  );
}
