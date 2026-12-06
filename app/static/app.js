// Hash router: "#/" is the home page, "#/v/<id>" the player, "#/settings" the settings.
import { mountHome } from "./home.js";
import { mountPlayer } from "./player.js";
import { mountSettings } from "./settings.js";

const root = document.getElementById("app");
let unmount = null;

function route() {
  if (unmount) {
    unmount();
    unmount = null;
  }
  root.replaceChildren();
  const match = /^#\/v\/([A-Za-z0-9_-]{11})$/.exec(location.hash);
  if (match) unmount = mountPlayer(root, match[1]);
  else if (location.hash === "#/settings") unmount = mountSettings(root);
  else unmount = mountHome(root);
}

window.addEventListener("hashchange", route);
route();
