// Listens for match results from the match engine and messages each user on Discord.
const net = require("net");

const PORT = Number(process.env.MATCH_PORT || 9001);

async function handleMatch(client, line) {
  try {
    const match = JSON.parse(line);
    const user = await client.users.fetch(String(match.discord_id));   // keep the ID a string
    const { title, company, url } = match.internship;
    await user.send(
      `New internship match (${match.match_percent}%): ${title}${company ? ` at ${company}` : ""}${url ? `\n${url}` : ""}`
    );
  } catch (err) {
    console.error("could not deliver match:", err.message);
  }
}

function startMatchReceiver(client) {
  const server = net.createServer((socket) => {
    let buffer = "";                                   // TCP can split or merge messages, so collect until "\n"
    socket.setEncoding("utf8");
    socket.on("data", (chunk) => {
      buffer += chunk;
      let newline;
      while ((newline = buffer.indexOf("\n")) !== -1) {
        const line = buffer.slice(0, newline);
        buffer = buffer.slice(newline + 1);
        if (line.trim()) handleMatch(client, line);
      }
    });
    socket.on("error", (err) => console.error("match socket error:", err.code));
  });
  server.listen(PORT, "127.0.0.1", () => console.log(`match receiver listening on ${PORT}`));
  return server;
}

module.exports = { startMatchReceiver };