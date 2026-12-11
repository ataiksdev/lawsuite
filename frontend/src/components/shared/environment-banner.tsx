/**
 * A fixed "TEST MODE" strip shown on every page of non-production builds,
 * so nobody mistakes staging for the live app. Driven by NEXT_PUBLIC_APP_ENV,
 * which is baked in at build time: set it to "staging" on the staging
 * frontend and leave it unset (or "production") on the live one.
 */
const APP_ENV = process.env.NEXT_PUBLIC_APP_ENV ?? "production";

export function isTestEnvironment(): boolean {
  return APP_ENV !== "production";
}

export function EnvironmentBanner() {
  if (!isTestEnvironment()) return null;

  return (
    <div
      role="status"
      className="sticky top-0 z-[1000] w-full bg-amber-400 px-3 py-1 text-center text-xs font-semibold text-black"
    >
      TEST MODE ({APP_ENV}): payments use Paystack test cards and no real money moves.
      Data here is separate from the live app.
    </div>
  );
}
