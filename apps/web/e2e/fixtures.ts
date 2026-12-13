import { expect, test as base } from "playwright/test";

/**
 * The only `test` the specs import. An uncaught page error fails the test that
 * ran it, so a pane that throws on load cannot pass on partial render. A
 * missing i18n key (logged by `src/i18n/index.ts` in dev) fails it too.
 */
export const test = base.extend<{ pageerrors: Error[]; missingKeys: string[] }>({
  pageerrors: [
    async ({ page }, use) => {
      const errors: Error[] = [];
      page.on("pageerror", (error) => errors.push(error));
      await use(errors);
      expect(errors).toEqual([]);
    },
    { auto: true },
  ],
  missingKeys: [
    async ({ page }, use) => {
      const missing: string[] = [];
      page.on("console", (msg) => {
        if (msg.type() === "error" && msg.text().startsWith("[i18n] missing key")) {
          missing.push(msg.text());
        }
      });
      await use(missing);
      expect(missing).toEqual([]);
    },
    { auto: true },
  ],
});
