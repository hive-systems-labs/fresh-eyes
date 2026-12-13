import { createClient } from "@supabase/supabase-js";

/**
 * Admin client. Bypasses row level security, so use it only where the
 * operation is not tied to a signed-in user (webhooks, scheduled jobs)
 * or needs the auth admin API (listing team members).
 */
export function createAdminClient() {
  return createClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_SERVICE_ROLE_KEY!,
    {
      auth: {
        autoRefreshToken: false,
        persistSession: false,
      },
    },
  );
}
