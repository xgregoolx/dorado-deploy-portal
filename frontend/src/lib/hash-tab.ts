import { useCallback, useEffect, useState } from "react";

/** Onglet actif mémorisé dans l'ancre d'URL : un lien ou un rechargement rouvre le même onglet. */
export function useHashTab<T extends string>(hashes: Record<T, string>, fallback: T): [T, (tab: T) => void] {
  const read = useCallback((): T => {
    const hash = window.location.hash.slice(1);
    const found = (Object.keys(hashes) as T[]).find((k) => hashes[k] === hash);
    return found ?? fallback;
  }, [hashes, fallback]);
  const [tab, setTab] = useState<T>(read);
  useEffect(() => {
    const onHash = () => setTab(read());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [read]);
  const change = useCallback(
    (next: T) => {
      setTab(next);
      history.replaceState(null, "", `#${hashes[next]}`);
    },
    [hashes],
  );
  return [tab, change];
}
