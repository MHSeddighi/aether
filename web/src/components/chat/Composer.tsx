import { useEffect, useRef, useState } from 'react';
import { AttachmentPrimitive, ComposerPrimitive, useAui, useAuiState } from '@assistant-ui/react';
import { Bot as BotGlyph, ChevronDown, Plus, Square, Wrench, X } from 'lucide-react';
import { useWorkspace } from '../../context/WorkspaceContext';
import { Menu, MenuItem } from '../ui/Menu';

/**
 * The composer.
 *
 * This is the only permanent UI in the chat, so it carries everything the user needs and nothing
 * else: attach, choose what kind of thing to build, write the request, send. The mode selector lives
 * *here* rather than in a header because the mode is part of the request — it qualifies what is
 * being described — so it belongs next to the words it qualifies, and disappears with the surface
 * when the user never touches it.
 *
 * The send/stop swap is Assistant UI's: Send is disabled when there is nothing to send, Stop exists
 * exactly while a run is in flight, and the runtime owns both transitions.
 */

/**
 * What kind of thing to build.
 *
 * Compact, and inside the input. The menu opens *above* the composer — it sits
 * at the bottom of the screen, and a panel opening downward simply falls off the
 * world. Each choice carries its description: the label says what it is, and the
 * second line says what it means you are about to do. Future modes are listed
 * but inert: a menu entry that says "Coming soon" and does nothing is a promise,
 * and designing builders the product does not have is how interfaces end up full
 * of half-features.
 */
const ModeSelector: React.FC = () => {
  const { t, agentMode, setAgentMode } = useWorkspace();
  const [open, setOpen] = useState(false);
  const anchor = useRef<HTMLDivElement>(null);

  return (
    <div className="relative" ref={anchor}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-haspopup="menu"
        data-testid="composer-mode"
        className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-full border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-lowest)] px-3 text-[length:var(--md-sys-typescale-label-md)] font-medium text-[var(--md-sys-color-on-surface)] transition-colors hover:bg-[var(--md-sys-color-state-hover)] hover:border-[var(--md-sys-color-outline)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--md-sys-color-primary)] focus-visible:ring-offset-2"
      >
        <BotGlyph size={14} />
        {t.botMode}
        <ChevronDown size={12} className="text-[var(--md-sys-color-on-surface-variant)]" />
      </button>

      <Menu
        open={open}
        anchorRef={anchor}
        onClose={() => setOpen(false)}
        label={t.modeMenuTitle}
        width={280}
        placement="above"
      >
        <MenuItem
          label={t.botMode}
          description={t.botModeDesc}
          icon={<BotGlyph size={13} />}
          selected={agentMode === 'agent-bot'}
          onClick={() => {
            setAgentMode('agent-bot');
            setOpen(false);
          }}
          testId="composer-mode-bot"
        />
        <MenuItem
          label={t.tools}
          description={t.toolsDesc}
          disabled
          icon={<Wrench size={13} />}
          supporting={t.comingSoon}
          onClick={() => setOpen(false)}
          testId="composer-mode-coming-soon"
        />
      </Menu>
    </div>
  );
};

/**
 * Attaching an existing bot like a file.
 *
 * Continuing a bot's development happens in a chat, and the bot joins that chat the same way a
 * document does: "+"-menu, pick it, a chip appears, the next turn targets it. The binding applies
 * to the conversation, so the chip disappears once the turn consumed it.
 */
const BotAttachmentSelector: React.FC = () => {
  const { t, attachBot, attachedBot, attachableBots } = useWorkspace();
  const [open, setOpen] = useState(false);
  const anchor = useRef<HTMLDivElement>(null);
  const attachedId: string | null = attachedBot?.id ?? null;

  if (attachedBot) {
    return (
      <span
        className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-[var(--md-sys-color-primary)] bg-[var(--md-sys-color-primary-container)] px-2.5 py-1.5 text-[length:var(--md-sys-typescale-label-sm)] font-medium text-[var(--md-sys-color-on-primary-container)]"
        data-testid="attached-bot-chip"
      >
        <BotGlyph size={12} />
        <span className="max-w-[140px] truncate">{attachedBot.name}</span>
        <button
          type="button"
          aria-label={t.removeAttachment}
          onClick={() => attachBot(null)}
          className="flex h-4 w-4 cursor-pointer items-center justify-center rounded-full hover:bg-[var(--md-sys-color-state-hover)]"
        >
          <X size={10} />
        </button>
      </span>
    );
  }

  return (
    <div className="relative shrink-0" ref={anchor}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-haspopup="menu"
        aria-label={t.attachBotTitle}
        data-testid="composer-attach-bot"
        className="flex h-9 w-9 cursor-pointer items-center justify-center rounded-full bg-[var(--md-sys-color-surface-container-high)] transition-colors duration-150 hover:bg-[var(--md-sys-color-state-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--md-sys-color-primary)] focus-visible:ring-offset-2"
      >
        <BotGlyph size={18} />
      </button>
      <Menu
        open={open}
        anchorRef={anchor}
        onClose={() => setOpen(false)}
        label={t.attachBotTitle}
        width={280}
        placement="above"
      >
        {attachableBots.filter((b) => b.id !== attachedId).length > 0 ? (
          attachableBots.map((bot) => (
            <MenuItem
              key={bot.id}
              label={bot.name}
              description={bot.description}
              icon={<BotGlyph size={13} />}
              onClick={() => {
                attachBot(bot);
                setOpen(false);
              }}
              testId={`composer-attach-bot-${bot.id}`}
            />
          ))
        ) : (
          <MenuItem label={t.noBotsYet} description={t.comingSoon} disabled onClick={() => setOpen(false)} />
        )}
      </Menu>
    </div>
  );
};

/** A file the user added, as a chip with one way out. */
const AttachmentChip: React.FC = () => {
  const { t } = useWorkspace();
  return (
    <AttachmentPrimitive.Root
      className="inline-flex items-center gap-1.5 rounded-full border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-lowest)] px-2.5 py-1.5 text-[length:var(--md-sys-typescale-label-sm)] font-medium text-[var(--md-sys-color-on-surface)] shadow-xs transition-all duration-150 hover:bg-[var(--md-sys-color-state-hover)] hover:border-[var(--md-sys-color-outline)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--md-sys-color-primary)] focus-visible:ring-offset-2"
      data-testid="attachment-chip"
    >
      <AttachmentPrimitive.Name />
      <AttachmentPrimitive.Remove
        aria-label={t.removeAttachment}
        className="flex h-6 w-6 shrink-0 cursor-pointer items-center justify-center rounded text-[var(--md-sys-color-on-surface-variant)] transition-colors hover:bg-[var(--md-sys-color-state-hover)]"
      >
        <X size={11} />
      </AttachmentPrimitive.Remove>
    </AttachmentPrimitive.Root>
  );
};

export const Composer: React.FC = () => {
  const { t, composerSeed, clearComposerSeed } = useWorkspace();
  const aui = useAui();
  const isRunning = useAuiState((s) => s.thread.isRunning);
  const attachmentCount = useAuiState((s) => s.composer.attachments.length);

  /**
   * Reopening an earlier request in the composer.
   *
   * The durable conversation is append-only, so editing a message in place cannot be represented.
   * Re-asking it is: the transcript gains a turn and nothing is lost.
   */
  useEffect(() => {
    if (!composerSeed) return;
    aui.composer.setText(composerSeed);
    clearComposerSeed();
  }, [aui, composerSeed, clearComposerSeed]);

  return (
    <ComposerPrimitive.Root
      className="relative rounded-[var(--md-shape-corner-xl)] border border-[var(--md-sys-color-outline)] bg-[var(--md-sys-color-surface-container-lowest)] shadow-md transition-colors focus-within:border-[var(--md-sys-color-outline)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--md-sys-color-primary)] focus-visible:ring-offset-2"
      data-testid="composer"
    >
      {/* Chips, not preview cards: an attachment is context for the turn, not the subject of it. */}
      {attachmentCount > 0 && (
        <div
          className="px-2.5 pt-2 flex flex-wrap gap-1.5"
          aria-label={t.attachFilesLabel}
          data-testid="composer-attachments"
        >
          <ComposerPrimitive.Attachments components={{ Attachment: AttachmentChip }} />
        </div>
      )}

      {/*
       * One rhythm for the whole row: a 36px tall field, 36px controls, and a
       * 6px container inset — so the send button's breathing room is measured
       * equal in all four directions, and every control sits on the same line.
       */}
      <div className="flex items-center gap-1 p-1.5">
        <ComposerPrimitive.AddAttachment
          multiple
          aria-label={t.attachFilesLabel}
          data-testid="composer-attach"
          className="flex h-9 w-9 shrink-0 cursor-pointer items-center justify-center rounded-full bg-[var(--md-sys-color-surface-container-high)] transition-colors duration-150 hover:bg-[var(--md-sys-color-state-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--md-sys-color-primary)] focus-visible:ring-offset-2"
        >
          <Plus size={18} />
        </ComposerPrimitive.AddAttachment>

        <ModeSelector />

        <BotAttachmentSelector />

        <ComposerPrimitive.Input
          rows={1}
          placeholder={t.buildPlaceholder}
          aria-label={t.buildPlaceholder}
          data-testid="composer-input"
          // Enter sends; Shift+Enter breaks the line. IME composition wins, or typing in Persian or
          // Japanese would send a half-finished word.
          submitMode="enter"
          addAttachmentOnPaste
          // Bounded growth: past this the field scrolls internally rather than pushing the
          // conversation off screen.
          maxRows={8}
          className="min-h-9 min-w-0 flex-1 resize-none bg-transparent py-2 text-[length:var(--md-sys-typescale-body-md)] leading-5 text-[var(--md-sys-color-on-surface)] focus-visible:outline-none focus-visible:ring-0 placeholder:text-[var(--md-sys-color-on-surface-variant)]"
        />

        {isRunning ? (
          <ComposerPrimitive.Cancel
            aria-label={t.stop}
            data-testid="composer-stop"
            className="flex h-9 w-9 shrink-0 cursor-pointer items-center justify-center rounded-full bg-[var(--md-sys-color-secondary-container)] text-[var(--md-sys-color-on-secondary-container)] transition-colors duration-150 hover:bg-[var(--md-sys-color-state-hover)] disabled:pointer-events-none disabled:opacity-30"
          >
            <Square size={12} fill="currentColor" />
          </ComposerPrimitive.Cancel>
        ) : (
          <ComposerPrimitive.Send
            aria-label={t.send}
            data-testid="composer-send"
            className="flex h-9 w-9 shrink-0 cursor-pointer items-center justify-center rounded-full bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)] shadow-md transition-all duration-150 hover:opacity-90 disabled:pointer-events-none disabled:opacity-30"
          >
            <SendGlyph />
          </ComposerPrimitive.Send>
        )}
      </div>

      </ComposerPrimitive.Root>
  );
};

/** An arrow, not a paper plane: one direction, one meaning. */
export const SendGlyph: React.FC = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path
      d="M12 19V5M5 12l7-7 7 7"
      stroke="currentColor"
      strokeWidth="2.4"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  </svg>
);

