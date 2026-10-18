import React from 'react';
import { useWorkspace } from '../../context/WorkspaceContext';
import { UnifiedSidebar } from '../navigation/UnifiedSidebar';
import { CommandPalette } from '../search/CommandPalette';

/**
 * Layout for every authenticated page: the primary sidebar, the routed viewport
 * and the global command palette. Which page renders inside the viewport is the
 * router's decision, not this component's.
 *
 * The sidebar is app chrome and is here on every page, the chat included. New Chat
 * belongs to it rather than to the conversation, which is what lets the chat itself
 * open with nothing on screen but the thread and the composer.
 */
export const AppShell: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { isRTL } = useWorkspace();

  return (
    <div
      className="flex h-screen w-screen overflow-hidden bg-[var(--md-sys-color-surface)] text-[var(--md-sys-color-on-surface)]"
      dir={isRTL ? 'rtl' : 'ltr'}
    >
      <UnifiedSidebar />

      <main className="relative h-full flex-1 overflow-hidden">{children}</main>

      <CommandPalette />
    </div>
  );
};