// One object: a channel does not deliver a message to the object that sent it, only to others
const channel = new BroadcastChannel("session");

/** Tells the other tabs that the session is now another one. */
export function announceLogin() {
  channel.postMessage("login");
}

export function onLoginElsewhere(listener: () => void) {
  channel.addEventListener("message", listener);
}
