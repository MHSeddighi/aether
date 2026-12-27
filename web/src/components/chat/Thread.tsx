import { ThreadPrimitive, useThreadViewport } from '@assistant-ui/react';
import { useWorkspace } from '../../context/WorkspaceContext';
import { Composer } from './Composer';
import { MessageItem, ScrollToLatest } from './MessageItem';

/**
 * The starting point: a question, one line of guidance, three ways in.
 *
 * Suggestions are plain text, not cards. Their whole job is to remove the blank page, and they
 * leave the moment there is a real conversation to read — an empty state that competes with the
 * transcript it precedes is just a slower transcript.
 */
const EmptyState: React.FC = () => {
  const { t, setComposerSeed } = useWorkspace();
  const suggestions = [t.suggestionSupport, t.suggestionSales, t.suggestionKnowledge, t.suggestionData];

  return (
    <div className="flex min-h-[52vh] flex-col justify-center px-4" data-testid="empty-state">
      <div className="mx-auto w-full max-w-[46rem] space-y-4">
        <h1 className="text-[length:var(--md-sys-typescale-display-lg)] font-semibold text-[var(--md-sys-color-on-surface)]">
          {t.whatDoYouWantToBuild}
        </h1>

        <p className="text-[length:var(--md-sys-typescale-body-md)] text-[var(--md-sys-color-on-surface-variant)]">
          {t.chatEmptyHint}
        </p>

        <div className="mt-6 flex flex-wrap gap-2">
          {suggestions.map((suggestion) => (
            <button
              key={suggestion}
              type="button"
              onClick={() => {
                setComposerSeed(suggestion);
                document.querySelector<HTMLTextAreaElement>('[data-testid=composer-input]')?.focus();
              }}
              data-testid="suggestion"
              className="cursor-pointer rounded-full border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-lowest)] px-3.5 py-2 text-[length:var(--md-sys-typescale-label-md)] font-medium text-[var(--md-sys-color-on-surface)] shadow-xs transition-all duration-150 ease-in-out hover:bg-[var(--md-sys-color-state-hover)] hover:border-[var(--md-sys-color-outline)] hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--md-sys-color-primary)] focus-visible:ring-offset-2"
            >
              {suggestion}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
};

/**
 * The conversation, as a bot-building session.
 *
 * The conversation *is* the interface: what you want, watching it get built, testing it and refining
 * it all happen in this one column. There is no header, no sidebar and no permanent configuration —
 * the preview appears only once there is a bot to preview, and collapses back into the thread.
 */
export const Thread: React.FC = () => (
  <ThreadPrimitive.Root className="flex h-full min-h-0 flex-col bg-[var(--md-sys-color-surface)]">
    <div className="relative min-h-0 flex-1 px-4 pb-6 sm:px-6 sm:pb-8">
      <ThreadPrimitive.Viewport
        autoScroll
        turnAnchor="bottom"
        className="h-full overflow-y-auto"
        data-testid="transcript"
      >
        <div className="mx-auto w-full max-w-[46rem] py-6 sm:py-8">
          <ThreadPrimitive.Empty>
            <EmptyState />
          </ThreadPrimitive.Empty>

          {/* One component for both senders: Assistant UI already knows the role, and the renderer
              branches on it, which keeps the two from drifting apart. The rhythm lives on this
              wrapper because the primitive itself is unstyled by design. */}
          <div className="space-y-7">
            <ThreadPrimitive.Messages components={{ Message: () => <MessageItem /> }} />
          </div>
        </div>
      </ThreadPrimitive.Viewport>

      <JumpToLatest />
    </div>

    <div className="shrink-0 bg-[var(--md-sys-color-surface)] pb-4 pt-2 sm:px-6">
      <div className="mx-auto max-w-[46rem]">
        <Composer />
      </div>
    </div>
  </ThreadPrimitive.Root>
);

/**
 * "Jump to the newest response".
 *
 * Rendered only when the viewport is away from the bottom. This is the affordance that makes
 * following-the-tail safe: because the return trip is always one click away, auto-scrolling can
 * follow the stream without ever trapping the reader further up.
 */
const JumpToLatest: React.FC = () => {
  const isAtBottom = useThreadViewport((s) => s.isAtBottom);
  if (isAtBottom) return null;

  return (
    <div className="pointer-events-none sticky bottom-4 flex justify-center">
      <div className="pointer-events-auto">
        <ScrollToLatest />
      </div>
    </div>
  );
};
