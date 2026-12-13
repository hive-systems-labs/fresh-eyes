import { createClient } from "@/lib/supabase/server";

export default async function JobsPage() {
  const supabase = createClient();

  // Row level security limits this to the jobs of the user's organisation.
  const { data: jobs } = await supabase
    .from("jobs")
    .select("id, title, status, scheduled_for, customers(name)")
    .order("scheduled_for", { ascending: true });

  return (
    <section>
      <h1>Jobs</h1>
      <table>
        <thead>
          <tr>
            <th scope="col">Job</th>
            <th scope="col">Customer</th>
            <th scope="col">Date</th>
            <th scope="col">Status</th>
          </tr>
        </thead>
        <tbody>
          {(jobs ?? []).map((job) => (
            <tr key={job.id}>
              <td>{job.title}</td>
              <td>{(job.customers as unknown as { name: string } | null)?.name ?? ""}</td>
              <td>{job.scheduled_for}</td>
              <td>{job.status}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
