/**
 * How the Ibercivis sign-in checks find their way around OpenRed: which page
 * to sign in on, what to press, where a person sees their own account. Every
 * label below is one a person reads on the page, in English, the language the
 * React app picks for a browser that asks for it.
 *
 * `start.sh` starts the API with IBERCIVIS_ACCOUNT_ONLY on, so these are the
 * checks of OpenRed with only the Ibercivis account open.
 */

import type { Page } from "playwright";
import { absent, setting } from "#conformance-suite";

const base = setting("OPENRED_WEB_BASE_URL", "http://localhost:3010");
const api = setting("OPENRED_API_BASE_URL", "http://localhost:8020");

export default {
  name: "OpenRed",
  base,

  signInPath: "/login",
  ibercivisOffer: (page) =>
    page.getByRole("button", { name: "Sign in with your Ibercivis account" }),
  profilePath: "/profile",
  // `/register` leads to `/login`.
  registration: { signUpPath: "/register" },

  existingAccounts: absent(
    "these checks run with IBERCIVIS_ACCOUNT_ONLY on, which refuses a " +
      "password sign-in",
  ),

  anonymousUse: {
    async use(page) {
      // The map, which anybody opens without an account. Its panel names the
      // project it shows: the active radiation project, read from the same
      // public list the page reads.
      const url = `${base}/api/projects/`;
      const response = await page.request.get(url);
      if (!response.ok()) {
        throw new Error(`The project list at ${url} answered ${response.status()}.`);
      }
      const projects: unknown = await response.json();
      if (!Array.isArray(projects)) {
        throw new Error(`The project list at ${url} is not a list.`);
      }
      const shown = projects.find(
        (project) =>
          project?.project_type === "radiation" && project?.is_active === true,
      );
      if (typeof shown?.name !== "string") {
        throw new Error(`No project at ${url} is an active radiation project.`);
      }
      await page.goto(`${base}/`);
      await page.getByText(shown.name).first().waitFor();
    },
  },

  // The Flutter client, at its own scheme. The API answers its sign-in with
  // the token the app sends as `Authorization: Token ...`.
  mobile: {
    client: {
      id: "openred",
      name: "OpenRed",
      secret: setting("OPENRED_CLIENT_SECRET", "openred-development-secret"),
      redirectUri: "es.ibercivis.openred:/oauth2redirect",
    },
    webCallback: `${base}/auth/ibercivis/callback`,
    signIn: `${api}/dj-rest-auth/ibercivis/`,
    async personIdentifier(answer) {
      if (typeof answer.key !== "string") {
        throw new Error(
          `The API answered a sign-in with ${JSON.stringify(Object.keys(answer))}, ` +
            "and no token.",
        );
      }
      const url = `${api}/dj-rest-auth/user/`;
      const who = await fetch(url, {
        headers: { authorization: `Token ${answer.key}` },
        signal: AbortSignal.timeout(5_000),
      });
      if (!who.ok) {
        throw new Error(
          `The token the app stored does not authenticate: ${url} answered ${who.status}.`,
        );
      }
      const account = (await who.json()) as { ibercivis_account_id?: unknown };
      if (typeof account.ibercivis_account_id !== "string") {
        throw new Error(
          `The account at ${url} has no Ibercivis account id: it answered ` +
            `${JSON.stringify(account)}.`,
        );
      }
      return account.ibercivis_account_id;
    },
  },

  async arrive(page) {
    // The callback page signs the person in and goes to the map.
    await page.waitForURL((url) => url.pathname === "/");
  },

  async personIdentifier(page) {
    // Through the menu, as a person goes there. Loading /profile itself sends
    // a signed-in person to the map: the app sends the page to /login before
    // it has read the stored sign-in, and /login sends them on to /.
    await openAccountMenu(page);
    await page.getByRole("menuitem", { name: "My Profile" }).click();
    await page.waitForURL((url) => url.pathname === "/profile");
    return (await page.getByRole("group", { name: "Ibercivis account" }).innerText()).trim();
  },

  async pressSignOut(page) {
    await openAccountMenu(page);
    // "Sign Out" goes through the sign-in service and loads `/` again. The
    // checks open `/login` next, and the browser does not go there while
    // that `/` is still loading. When no `/` loads, the checks say why: that
    // is no reason to fail here.
    const loaded = page.waitForEvent("load", { timeout: 15_000 }).catch(() => undefined);
    await page.getByRole("menuitem", { name: "Sign Out" }).click();
    await loaded;
  },
};

/** Opens the menu behind the person's avatar, which shows an initial, so it
 *  is found by being the avatar. It renders only once the app knows the
 *  person is signed in. */
async function openAccountMenu(page: Page): Promise<void> {
  await page.goto(`${base}/`);
  await page.locator("button:has(.MuiAvatar-root)").first().click();
}
