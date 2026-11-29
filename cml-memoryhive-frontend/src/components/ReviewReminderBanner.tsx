/**
 * ReviewReminderBanner
 *
 * Shows an escalating in-app review reminder for saved items:
 *  - 1st reminder: 1 minute after creation
 *  - After 1st Keep: 1 hour later
 *  - After 2nd+ Keep: 1 day later
 * User gets 2 options per item:
 *  - Keep  → dismiss now, schedule next reminder (1 hour, then 1 day)
 *  - Delete → permanently delete the item from storage
 *
 * State is tracked per item in localStorage so reminders survive page reloads.
 */

import { Bell, Trash2, BookmarkCheck, X } from 'lucide-react';
import { useMemo, useState, useCallback, useRef, useEffect } from 'react';
import type { Item } from '../types/api';
import { useLibraryStore } from '../store/libraryStore';

// ── Timing constants (escalating: 1 min -> 1 hour -> 1 day) ──────────────────
const FIRST_REMINDER_MS = 1 * 60 * 1000;       // 1 minute
const KEEP_SCHEDULE_MS = [
  60 * 60 * 1000,                              // 1 hour (after 1st Keep)
  24 * 60 * 60 * 1000,                         // 1 day  (after 2nd+ Keep)
] as const;
const TICK_INTERVAL_MS = 15 * 1000;            // re-check due items every 15s

// ── localStorage helpers ─────────────────────────────────────────────────────
const STORAGE_KEY = 'memoryhive:review-state-v2';

interface ItemReviewState {
  nextReminderAt?: number; // timestamp: when to show again after "Keep"
  keepCount?: number;      // number of times user clicked "Keep"
  deleted?: true;          // user chose to delete — never show again
}

type ReviewStateMap = Record<string, ItemReviewState>;

function loadState(): ReviewStateMap {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return raw ? (JSON.parse(raw) as ReviewStateMap) : {};
  } catch {
    return {};
  }
}

function saveState(state: ReviewStateMap): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch { /* ignore quota errors */ }
}

// ── Helpers ───────────────────────────────────────────────────────────────────
function getNextKeepDelayMs(keepCount: number): number {
  const index = Math.min(keepCount, KEEP_SCHEDULE_MS.length - 1);
  return KEEP_SCHEDULE_MS[index];
}

function isDue(item: Item, state: ReviewStateMap, now: number): boolean {
  if (item.is_archived) return false;
  const entry = state[item.id];
  if (entry?.deleted) return false;

  if (entry?.nextReminderAt !== undefined) {
    // Already kept — show again when the scheduled window (1h, then 1d) is up
    return now >= entry.nextReminderAt;
  }
  // First-time: show after 1 minute from creation
  return now - new Date(item.created_at).getTime() >= FIRST_REMINDER_MS;
}

function formatRelative(isoString: string, now: number): string {
  const elapsedMs = Math.max(0, now - new Date(isoString).getTime());
  const minutes = Math.floor(elapsedMs / 60_000);
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min${minutes === 1 ? '' : 's'} ago`;
  const hours = Math.floor(elapsedMs / 3_600_000);
  if (hours < 24) return `${hours} hr${hours === 1 ? '' : 's'} ago`;
  const days = Math.floor(elapsedMs / 86_400_000);
  if (days === 1) return 'yesterday';
  return `${days} days ago`;
}

// ── Component ─────────────────────────────────────────────────────────────────
interface Props {
  items: Item[];
}

export default function ReviewReminderBanner({ items }: Props) {
  const deleteItem = useLibraryStore((s) => s.deleteItem);

  // Local copy of review state — drives re-renders on user action
  const [reviewState, setReviewState] = useState<ReviewStateMap>(loadState);
  const [now, setNow] = useState<number>(() => Date.now());

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), TICK_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, []);

  // Items currently needing attention
  const dueItems = useMemo(
    () => items.filter((item) => isDue(item, reviewState, now)),
    [items, reviewState, now],
  );

  // Track which cards are in a "confirming delete" state
  const [confirmingDelete, setConfirmingDelete] = useState<Set<string>>(new Set());

  // Track items being deleted (spinner state)
  const deletingRef = useRef<Set<string>>(new Set());
  const [, forceRender] = useState(0);

  const updateItemState = useCallback((id: string, patch: ItemReviewState) => {
    const current = loadState();
    const next = { ...current, [id]: { ...current[id], ...patch } };
    saveState(next);
    setReviewState(next);
  }, []);

  // ── Keep ──────────────────────────────────────────────────────────────────
  const handleKeep = useCallback((id: string) => {
    const currentKeepCount = loadState()[id]?.keepCount ?? 0;
    const delayMs = getNextKeepDelayMs(currentKeepCount);
    updateItemState(id, {
      keepCount: currentKeepCount + 1,
      nextReminderAt: Date.now() + delayMs,
    });
  }, [updateItemState]);

  // ── Delete ────────────────────────────────────────────────────────────────
  const handleDelete = useCallback(async (id: string) => {
    deletingRef.current.add(id);
    forceRender((n) => n + 1);
    try {
      await deleteItem(id);
      updateItemState(id, { deleted: true });
    } catch {
      // store already shows error toast; just clear spinner
    } finally {
      deletingRef.current.delete(id);
      forceRender((n) => n + 1);
    }
  }, [deleteItem, updateItemState]);

  const toggleConfirmDelete = useCallback((id: string) => {
    setConfirmingDelete((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  if (dueItems.length === 0) return null;

  const MAX_VISIBLE = 3;
  const visible = dueItems.slice(0, MAX_VISIBLE);
  const overflow = dueItems.length - MAX_VISIBLE;

  return (
    <section className="review-reminder-section" aria-label="Review reminders">
      {/* ── Header ── */}
      <div className="review-reminder-header">
        <Bell size={15} aria-hidden="true" />
        <span>
          {dueItems.length === 1
            ? "It's been a while — review this saved item"
            : `${dueItems.length} saved items are waiting for your review`}
        </span>
      </div>

      {/* ── Cards ── */}
      <ul className="review-reminder-list" role="list">
        {visible.map((item) => {
          const isConfirming = confirmingDelete.has(item.id);
          const isDeleting   = deletingRef.current.has(item.id);
          const keepCount    = reviewState[item.id]?.keepCount ?? 0;
          const nextDelayLabel = keepCount === 0 ? '1 hour' : '1 day';
          const label = item.title || item.url || item.raw_text?.slice(0, 60) || 'Untitled item';

          return (
            <li key={item.id} className={`review-reminder-card${isConfirming ? ' confirming' : ''}`}>
              {/* Info */}
              <div className="review-reminder-card-body">
                <span className="review-reminder-title" title={label}>{label}</span>
                <span className="review-reminder-meta">
                  Saved {formatRelative(item.created_at, now)} · Review to keep or delete
                </span>
              </div>

              {/* Actions */}
              <div className="review-reminder-actions">
                {!isConfirming ? (
                  <>
                    {/* Keep */}
                    <button
                      type="button"
                      className="rrb-btn rrb-keep"
                      onClick={() => handleKeep(item.id)}
                      title={`Keep this item — remind me again in ${nextDelayLabel}`}
                    >
                      <BookmarkCheck size={14} aria-hidden="true" />
                      Keep
                    </button>

                    {/* Delete (asks for confirmation) */}
                    <button
                      type="button"
                      className="rrb-btn rrb-delete-prompt"
                      onClick={() => toggleConfirmDelete(item.id)}
                      title="Delete this item permanently"
                    >
                      <Trash2 size={14} aria-hidden="true" />
                      Delete
                    </button>
                  </>
                ) : (
                  /* Confirmation strip */
                  <>
                    <span className="rrb-confirm-text">Delete permanently?</span>
                    <button
                      type="button"
                      className="rrb-btn rrb-confirm-yes"
                      disabled={isDeleting}
                      onClick={() => void handleDelete(item.id)}
                    >
                      {isDeleting ? 'Deleting…' : 'Yes, delete'}
                    </button>
                    <button
                      type="button"
                      className="rrb-btn rrb-confirm-no"
                      onClick={() => toggleConfirmDelete(item.id)}
                    >
                      <X size={13} aria-hidden="true" /> Cancel
                    </button>
                  </>
                )}
              </div>
            </li>
          );
        })}

        {/* Overflow indicator */}
        {overflow > 0 && (
          <li className="review-reminder-overflow">
            + {overflow} more item{overflow > 1 ? 's' : ''} need review
          </li>
        )}
      </ul>
    </section>
  );
}
