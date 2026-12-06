// Hash router: "#/" is the home page, "#/v/<id>" the player.
import { mountHome } from "./home.js";
import { mountPlayer } from "./player.js";

const root = document.getElementById("app");
let unmount = null;

function route() {
  if (unmount) {
    unmount();
    unmount = null;
  }
  root.replaceChildren();
  const match = /^#\/v\/([A-Za-z0-9_-]{11})$/.exec(location.hash);
  unmount = match ? mountPlayer(root, match[1]) : mountHome(root);
}

window.addEventListener("hashchange", route);
route();
