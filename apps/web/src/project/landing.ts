import type { ProjectLandingHook } from "../lib/postAuthLanding.ts";

/**
 * Project-owned landing path hook. Set it to change where sign-in lands and
 * what `/` shows for signed-in users; `null` keeps the current behaviour.
 *
 * ```ts
 * export const projectLandingPath: ProjectLandingHook | null = () => "/things";
 * export const projectLandingPath: ProjectLandingHook | null = async () => "/things";
 * ```
 */
export const projectLandingPath: ProjectLandingHook | null = null;
