import AsyncStorage from '@react-native-async-storage/async-storage';
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';

import { SCREENSHOT_MODE, SCREENSHOT_SAVED_IDS } from '../config';
import { supabase } from '../lib/supabase';
import { useAuth } from './AuthContext';
import { mergeHydrated, readSavedIds, toggleId, type PendingFavouriteOp } from './favouritesStore';

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const STORAGE_KEY = 'farmdirect.favourites.v1';

interface FavouritesState {
  ids: string[];
  isFavourite: (id: string) => boolean;
  toggleFavourite: (id: string) => void;
  /** Replaces the whole list (used when syncing with the account). */
  setAll: (ids: string[]) => void;
  /** False until the list saved on this phone has been read. Saves made before then are kept and merged. */
  hydrated: boolean;
  storageIssue: 'read' | 'write' | null;
  retryStorage: () => void;
}

const FavouritesContext = createContext<FavouritesState | null>(null);

export function FavouritesProvider({ children }: { children: ReactNode }) {
  const [ids, setIds] = useState<string[]>([]);
  const [hydrated, setHydrated] = useState(false);
  const [storageIssue, setStorageIssue] = useState<FavouritesState['storageIssue']>(null);
  const [attempt, setAttempt] = useState(0);
  const writes = useRef(Promise.resolve());
  const retryStorage = useCallback(() => {
    setStorageIssue(null);
    setAttempt((number) => number + 1);
  }, []);
  /** The latest list, updated synchronously so quick repeated taps never act on a stale copy. */
  const idsRef = useRef<string[]>([]);
  /** Saves and unsaves made before storage was read; replayed on top of the stored list. */
  const pendingRef = useRef<PendingFavouriteOp[]>([]);
  const hydratedRef = useRef(false);

  const commit = useCallback((next: string[]) => {
    idsRef.current = next;
    setIds(() => next);
  }, []);

  useEffect(() => {
    if (hydratedRef.current) return;
    let cancelled = false;
    readSavedIds(() => AsyncStorage.getItem(STORAGE_KEY), SCREENSHOT_MODE ? SCREENSHOT_SAVED_IDS : [])
      .then((stored) => {
        if (cancelled) return;
        commit(mergeHydrated(stored, pendingRef.current));
        pendingRef.current = [];
        hydratedRef.current = true;
        setHydrated(true);
      })
      .catch(() => {
        if (!cancelled) setStorageIssue('read');
      });
    return () => { cancelled = true; };
  }, [attempt, commit]);

  // Write to storage only once the stored list has been read, so an early save never overwrites it.
  useEffect(() => {
    if (!hydrated) return;
    let cancelled = false;
    // Serialise writes so an earlier snapshot cannot finish after a later one.
    writes.current = writes.current
      .then(() => AsyncStorage.setItem(STORAGE_KEY, JSON.stringify(ids)))
      .then(
        () => { if (!cancelled) setStorageIssue(null); },
        () => { if (!cancelled) setStorageIssue('write'); },
      );
    return () => { cancelled = true; };
  }, [attempt, ids, hydrated]);

  // When signed in, favourites follow the account: merge this phone's list with the account's.
  // Waits for the phone's list so the merge never starts from an empty list.
  const { userId } = useAuth();

  useEffect(() => {
    if (!supabase || !userId || !hydrated) return;
    const client = supabase;
    let cancelled = false;
    (async () => {
      const { data, error } = await client.from('favourites').select('farm_id');
      if (error || cancelled) return;
      const remote = (data ?? []).map((r) => r.farm_id as string);
      const missing = idsRef.current.filter((id) => UUID.test(id) && !remote.includes(id));
      if (missing.length > 0) {
        await client
          .from('favourites')
          .upsert(missing.map((farm_id) => ({ user_id: userId, farm_id })), { ignoreDuplicates: true });
      }
      if (!cancelled) commit([...new Set([...idsRef.current, ...remote])]);
    })().catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [userId, hydrated, commit]);

  const toggleFavourite = useCallback(
    (id: string) => {
      const adding = !idsRef.current.includes(id);
      if (!hydratedRef.current) pendingRef.current.push({ id, op: adding ? 'add' : 'remove' });
      commit(toggleId(idsRef.current, id));
      if (supabase && userId && UUID.test(id)) {
        const request = adding
          ? supabase.from('favourites').upsert({ user_id: userId, farm_id: id }, { ignoreDuplicates: true })
          : supabase.from('favourites').delete().eq('user_id', userId).eq('farm_id', id);
        Promise.resolve(request).catch(() => {});
      }
    },
    [commit, userId],
  );

  const setAll = useCallback((next: string[]) => commit([...new Set(next)]), [commit]);

  const value = useMemo<FavouritesState>(
    () => ({
      ids,
      isFavourite: (id) => ids.includes(id),
      toggleFavourite,
      setAll,
      hydrated,
      storageIssue,
      retryStorage,
    }),
    [ids, toggleFavourite, setAll, hydrated, storageIssue, retryStorage],
  );

  return <FavouritesContext.Provider value={value}>{children}</FavouritesContext.Provider>;
}

export function useFavourites(): FavouritesState {
  const ctx = useContext(FavouritesContext);
  if (!ctx) throw new Error('useFavourites must be used inside <FavouritesProvider>');
  return ctx;
}
