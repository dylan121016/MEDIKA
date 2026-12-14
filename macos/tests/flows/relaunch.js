// Phase "relaunch": after quitting during an import, what the imports look like.
const list = async () => ((await api("GET", "/api/imports")).data || []).slice(0, 5).map((i) => `${i.label || i.source}: ${i.status}${i.message ? " (" + i.message + ")" : ""}`);
out.right = await list();
await sleep(10000);
out.after10s = await list();
await go("#/add", 2500);
await snap("relaunch-add");
return out;
