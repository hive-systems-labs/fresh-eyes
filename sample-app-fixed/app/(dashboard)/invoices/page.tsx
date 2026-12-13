import { redirect } from "next/navigation";
import { getSessionContext } from "@/lib/auth/session";
import { createClient } from "@/lib/supabase/server";
import { formatMoney } from "@/lib/billing/totals";

export default async function InvoicesPage() {
  const session = await getSessionContext();
  if (!session) {
    redirect("/login");
  }

  const supabase = createClient();

  const { data: invoices } = await supabase
    .from("invoices")
    .select("id, number, status, total_cents, due_date, customers(name)")
    .eq("org_id", session.orgId)
    .order("due_date", { ascending: false });

  return (
    <section>
      <h1>Invoices</h1>
      <table>
        <thead>
          <tr>
            <th scope="col">Number</th>
            <th scope="col">Customer</th>
            <th scope="col">Due</th>
            <th scope="col">Total</th>
            <th scope="col">Status</th>
          </tr>
        </thead>
        <tbody>
          {(invoices ?? []).map((invoice) => (
            <tr key={invoice.id}>
              <td>{invoice.number}</td>
              <td>{(invoice.customers as unknown as { name: string } | null)?.name ?? ""}</td>
              <td>{invoice.due_date}</td>
              <td>{formatMoney(invoice.total_cents)}</td>
              <td>{invoice.status}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
