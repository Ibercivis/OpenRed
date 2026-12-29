/**
 * How the Ibercivis sign-in checks find their way around OpenRed: which page
 * to sign in on, what to press, where a person sees their own account. Every
 * label below is one a person reads on the page, in English, the language the
 * React app picks for a browser that asks for it.
 *
 * The checks run twice: with IBERCIVIS_ACCOUNT_ONLY off (`existingAccounts`)
 * and with it on (`closedState`).
 */

import type { Page } from "playwright";
import { type Trying, type WayIn, absent, setting } from "#conformance-suite";

const base = setting("OPENRED_WEB_BASE_URL", "http://localhost:3010");
const api = setting("OPENRED_API_BASE_URL", "http://localhost:8020");
const accountOnly = setting("CONFORMANCE_SWITCH", "open") === "closed";

// An account `seed_local` makes, with a password and a confirmed address.
const ada = {
  email: setting("OPENRED_EXISTING_EMAIL", "ada@openred.invalid"),
  password: setting("OPENRED_EXISTING_PASSWORD", "devpass12345"),
  shownAs: setting("OPENRED_EXISTING_SHOWN_AS", "ada@openred.invalid"),
};

// The version of the text the Flutter client shows before an account is made,
// `IBERCIVIS_NEW_ACCOUNT_WORDING` in openred/settings.py.
const newAccountWording = "2026-12-new-account-placeholder";

/** A request the React app or the Flutter client sends to the API, and the
 *  code the API refuses it with while IBERCIVIS_ACCOUNT_ONLY is on. */
function closedRoute(
  path: string,
  body: (trying: Trying) => Record<string, string>,
): WayIn {
  return {
    refusal: /"code":\s*"ibercivis_account_only"/,
    attempt: (trying) =>
      fetch(`${api}${path}`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(body(trying)),
        signal: AbortSignal.timeout(5_000),
      }),
  };
}

export default {
  name: "OpenRed",
  base,

  // With IBERCIVIS_ACCOUNT_ONLY off, `/login` has no Ibercivis button. This
  // address shows the same page with the button.
  signInPath: accountOnly ? "/login" : "/login?ibercivis",
  ibercivisOffer: (page) =>
    page.getByRole("button", { name: "Sign in with your Ibercivis account" }),
  profilePath: "/profile",

  existingAccounts: {
    ...ada,
    registration: absent(
      "the React app has no sign-up form: `/register` leads to `/login` " +
        "whether IBERCIVIS_ACCOUNT_ONLY is on or off",
    ),
  },

  closedState: {
    account: ada,
    // The React app sends no registration. The Flutter client does.
    registration: {
      signUpPath: "/register",
      ...closedRoute("/dj-rest-auth/registration/", ({ newAddress }) => ({
        email: newAddress,
        password1: "a-new-and-long-enough-password",
        password2: "a-new-and-long-enough-password",
      })),
    },
    passwordSignIn: closedRoute("/dj-rest-auth/login/", ({ account }) => ({
      email: account.email,
      password: account.password,
    })),
    passwordReset: closedRoute(
      "/dj-rest-auth/password/reset/",
      ({ account }) => ({ email: account.email }),
    ),
    // No real Google token can be made here, so the API refuses this one with
    // the setting off too, but without the code.
    ownProviders: {
      Google: closedRoute("/dj-rest-auth/google/", () => ({
        access_token: "not-a-google-token",
      })),
    },
  },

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
    // With IBERCIVIS_ACCOUNT_ONLY on, the API asks before it makes an account.
    accept: (offer: Record<string, unknown>) =>
      fetch(`${api}/dj-rest-auth/ibercivis/new-account/`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          new_account_ticket: offer.new_account_ticket,
          wording: newAccountWording,
        }),
        signal: AbortSignal.timeout(5_000),
      }),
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
    // The callback page signs the person in and goes to the map. With
    // IBERCIVIS_ACCOUNT_ONLY on, it first offers to link the account that
    // already has the person's address, or to create one when none does.
    const atTheMap = (url: URL) => url.pathname === "/";
    const accept = page.getByRole("button", {
      name: /^(Link|Create) my account$/,
    });
    await Promise.race([accept.waitFor(), page.waitForURL(atTheMap)]);
    if (await accept.isVisible()) {
      await accept.click();
      await page.waitForURL(atTheMap);
    }
  },

  async personIdentifier(page) {
    // Through the menu, as a person goes there.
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
