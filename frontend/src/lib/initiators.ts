/** WWPN FC lisible (20:08:c4:…) ; IQN inchangé. */
export function formatInitiator(kind: string, id: string) {
  const raw = id.replace(/:/g, "");
  return kind === "fc" && /^[0-9a-f]{16}$/i.test(raw) ? raw.match(/../g)!.join(":") : id;
}

