import { signIn } from "./actions";

export default function LoginPage({
  searchParams,
}: {
  searchParams: { error?: string; next?: string };
}) {
  return (
    <main className="auth">
      <h1>Sign in to Hodwick</h1>

      {searchParams.error ? (
        <p role="alert" className="error">
          The email or password is not correct.
        </p>
      ) : null}

      <form action={signIn}>
        <input type="hidden" name="next" value={searchParams.next ?? "/jobs"} />

        <label htmlFor="email">Email</label>
        <input id="email" name="email" type="email" autoComplete="email" required />

        <label htmlFor="password">Password</label>
        <input
          id="password"
          name="password"
          type="password"
          autoComplete="current-password"
          required
        />

        <button type="submit">Sign in</button>
      </form>
    </main>
  );
}
