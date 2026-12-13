"use client";

import { useEffect, useState } from "react";
import { adminDb } from "../lib/db/admin";

export function TeamPanel() {
  const [rows, setRows] = useState<any[]>([]);
  useEffect(() => {
    adminDb.from("members").select("*").then(({ data }) => setRows(data ?? []));
  }, []);
  return <ul>{rows.map((r) => <li key={r.user_id}>{r.role}</li>)}</ul>;
}
