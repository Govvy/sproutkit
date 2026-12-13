import assert from "node:assert/strict";
import { test } from "node:test";

import {
  resolveAfterAuthRedirect,
  resolveHomeRoute,
  resolvePostAuthLanding,
  type ProjectLandingHook,
} from "./postAuthLanding.ts";

function spyHook(impl: ReturnType<ProjectLandingHook>) {
  let calls = 0;
  const hook: ProjectLandingHook = () => {
    calls += 1;
    return impl;
  };
  return { hook, calls: () => calls };
}

async function captureConsoleError(fn: () => Promise<string>) {
  const errors: unknown[][] = [];
  const real = console.error;
  console.error = (...args: unknown[]) => {
    errors.push(args);
  };
  try {
    const result = await fn();
    return { result, errors };
  } finally {
    console.error = real;
  }
}

test("no hook resolves to the default home page (AC-1)", async () => {
  assert.equal(await resolvePostAuthLanding(null), "/");
  assert.equal(await resolvePostAuthLanding(undefined), "/");
  assert.equal(await resolveAfterAuthRedirect({}), "/");
  assert.equal(await resolveAfterAuthRedirect({ hook: null }), "/");
});

test("sync and async hooks resolve to their path (AC-2)", async () => {
  assert.equal(await resolvePostAuthLanding(() => "/things"), "/things");
  assert.equal(await resolvePostAuthLanding(async () => "/things"), "/things");
  assert.equal(
    await resolveAfterAuthRedirect({ hook: async () => "/things" }),
    "/things",
  );
});

test("a pending invitation wins and the hook is never consulted (AC-3)", async () => {
  const { hook, calls } = spyHook("/things");
  const result = await resolveAfterAuthRedirect({
    invitationToken: "tok en/x",
    recordedDest: "/recorded",
    hook,
  });
  assert.equal(result, "/invitations/accept?token=tok%20en%2Fx");
  assert.equal(calls(), 0);
});

test("a valid recorded destination wins and the hook is never consulted (AC-4)", async () => {
  const { hook, calls } = spyHook("/things");
  const result = await resolveAfterAuthRedirect({
    recordedDest: "/recorded?page=2#top",
    hook,
  });
  assert.equal(result, "/recorded?page=2#top");
  assert.equal(calls(), 0);
});

test("an off-origin-looking recorded destination falls through to the hook (AC-5)", async () => {
  for (const recordedDest of ["//evil.example/x", "/\\evil.example/x"]) {
    const { hook, calls } = spyHook("/things");
    assert.equal(
      await resolveAfterAuthRedirect({ recordedDest, hook }),
      "/things",
      recordedDest,
    );
    assert.equal(calls(), 1, recordedDest);
  }
});

test("a throwing hook falls back to / and logs the failure (AC-6)", async () => {
  const { result, errors } = await captureConsoleError(() =>
    resolvePostAuthLanding(() => {
      throw new Error("boom");
    }),
  );
  assert.equal(result, "/");
  assert.equal(errors.length, 1);
  assert.match(String(errors[0]?.[0]), /\[postAuthLanding\]/);
});

test("a rejecting hook falls back to / and logs the failure (AC-6)", async () => {
  const { result, errors } = await captureConsoleError(() =>
    resolvePostAuthLanding(async () => {
      throw new Error("boom");
    }),
  );
  assert.equal(result, "/");
  assert.equal(errors.length, 1);
  assert.match(String(errors[0]?.[0]), /\[postAuthLanding\]/);
});

test("unusable hook results fall back to / (AC-7)", async () => {
  for (const value of [null, undefined, "", "/", "//evil.example/x", "https://evil.example/x"]) {
    assert.equal(
      await resolvePostAuthLanding(() => value),
      "/",
      String(value),
    );
  }
});

test("a hook result with query and fragment is kept (AC-7)", async () => {
  assert.equal(
    await resolvePostAuthLanding(() => "/things?x=1#y"),
    "/things?x=1#y",
  );
});

test("a root hook result with query or fragment resolves to the default home (AC-7, R1)", async () => {
  for (const value of ["/?x=1", "/#y", "/?x=1#y"]) {
    assert.equal(await resolvePostAuthLanding(() => value), "/", value);
    assert.equal(
      await resolveAfterAuthRedirect({ hook: () => value }),
      "/",
      value,
    );
  }
});

test("home route shows the dashboard for root hook results with query or fragment (AC-8, R1)", async () => {
  for (const value of ["/?x=1", "/#y"]) {
    assert.deepEqual(
      await resolveHomeRoute({ workspaceCount: 1, hook: () => value }),
      { type: "dashboard" },
      value,
    );
  }
  assert.deepEqual(
    await resolveHomeRoute({
      workspaceCount: 1,
      hook: () => "/things?x=1#y",
    }),
    { type: "navigate", to: "/things?x=1#y" },
  );
});

test("a recorded root destination with query is kept as recorded (AC-4)", async () => {
  const { hook, calls } = spyHook("/things");
  assert.equal(
    await resolveAfterAuthRedirect({ recordedDest: "/?x=1", hook }),
    "/?x=1",
  );
  assert.equal(calls(), 0);
});

test("home route navigates to the hook path for a workspace user (AC-8)", async () => {
  assert.deepEqual(
    await resolveHomeRoute({ workspaceCount: 1, hook: () => "/things" }),
    { type: "navigate", to: "/things" },
  );
  assert.deepEqual(
    await resolveHomeRoute({ workspaceCount: 2, hook: async () => "/things?x=1" }),
    { type: "navigate", to: "/things?x=1" },
  );
});

test("home route shows the dashboard with no usable hook path (AC-8)", async () => {
  assert.deepEqual(await resolveHomeRoute({ workspaceCount: 1, hook: null }), {
    type: "dashboard",
  });
  assert.deepEqual(
    await resolveHomeRoute({ workspaceCount: 1, hook: () => "/" }),
    { type: "dashboard" },
  );
  const { result, errors } = await (async () => {
    const captured: unknown[][] = [];
    const real = console.error;
    console.error = (...args: unknown[]) => {
      captured.push(args);
    };
    try {
      return {
        result: await resolveHomeRoute({
          workspaceCount: 1,
          hook: () => {
            throw new Error("boom");
          },
        }),
        errors: captured,
      };
    } finally {
      console.error = real;
    }
  })();
  assert.deepEqual(result, { type: "dashboard" });
  assert.equal(errors.length, 1);
});

test("home route shows the dashboard for a user with no workspace, hook unconsulted (AC-9)", async () => {
  const { hook, calls } = spyHook("/things");
  assert.deepEqual(await resolveHomeRoute({ workspaceCount: 0, hook }), {
    type: "dashboard",
  });
  assert.equal(calls(), 0);
});
