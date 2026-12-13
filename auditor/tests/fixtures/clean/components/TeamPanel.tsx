"use client";

import { useEffect, useState } from "react";
import { browserDb } from "../lib/db/browser";

export function TeamPanel() {
  const [rows, setRows] = useState<any[]>([]);
  useEffect(() => {
    browserDb.from("members").select("*").then(({ data }) => setRows(data ?? []));
  }, []);
  return <ul>{rows.map((r) => <li key={r.user_id}>{r.role}</li>)}</ul>;
}
