"use strict";

// Stands in for Node.js's http and https in the wallet worker (webpack.site.js). HttpClient.ts makes connection agents
// of them for Node.js; in a browser, requests go through the browser's own XMLHttpRequest and no agent is used.
class Agent {}

module.exports = { Agent };
