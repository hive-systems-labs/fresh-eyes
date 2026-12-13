import "server-only";
import { createClient } from "@supabase/supabase-js";

/**
 * Admin client. Bypasses row level security, so use it only where the
 * operation is not tied to a signed-in user (webhooks, scheduled jobs)
 * or needs the auth admin API (listing team members).
 *
 * Server only: the "server-only" import makes the build fail if a client
 * component imports this module, and the key has no NEXT_PUBLIC_ prefix,
 * so it is never included in the browser bundle.
 */
export function createAdminClient() {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const serviceRoleKey = process.env.SUPABASE_SERVICE_ROLE_KEY;

  if (!url || !serviceRoleKey) {
    throw new Error("Supabase admin client is not configured");
  }

  return createClient(url, serviceRoleKey, {
    auth: {
      autoRefreshToken: false,
      persistSession: false,
    },
  });
}
