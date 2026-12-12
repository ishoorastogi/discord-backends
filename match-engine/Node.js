const net = require("net");

function sendEvent(resume, internship) {
  return new Promise((resolve, reject) => {
    const socket = net.createConnection({ host: "127.0.0.1", port: 9000 }, () => {
      socket.end(JSON.stringify({ resume, internship }) + "\n", resolve);   // send, then close
    });
    socket.on("error", reject);
  });
}