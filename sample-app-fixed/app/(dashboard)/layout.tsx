import Link from "next/link";
import { redirect } from "next/navigation";
import type { ReactNode } from "react";
import { getSessionContext } from "@/lib/auth/session";
import { signOut } from "@/app/login/actions";

export default async function DashboardLayout({ children }: { children: ReactNode }) {
  const session = await getSessionContext();

  if (!session) {
    redirect("/login");
  }

  return (
    <div className="shell">
      <nav aria-label="Main">
        <Link href="/jobs">Jobs</Link>
        <Link href="/invoices">Invoices</Link>
        <Link href="/settings">Settings</Link>
        <form action={signOut}>
          <button type="submit">Sign out</button>
        </form>
      </nav>
      <main>{children}</main>
    </div>
  );
}
