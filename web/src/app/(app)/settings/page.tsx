"use client";

import { type FormEvent, useState } from "react";
import { useBranches } from "@/components/hooks";
import { useCan, useSession } from "@/components/session";
import { Badge, Button, ErrorNote, Field, Input, Loading, PageHeader, Panel, Select, Table, Td, Th, useToast } from "@/components/ui";
import { ApiError, apiSend, sessionSend, useApi } from "@/lib/api";
import type { Member, Role } from "@/lib/types";

const ROLE_HELP: Record<Role, string> = {
  owner: "Everything, including members",
  admin: "Branches, members and all data",
  manager: "Imports, stock changes, reorder decisions",
  viewer: "Can look but not change anything",
};

function CreateBusiness() {
  const { refresh } = useSession();
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const b = await apiSend<{ id: string }>("POST", "auth/business", { name });
      await sessionSend("business", { business_id: b.id });
      await refresh();
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- full reload on purpose: clears every cached response from the previous session or business
      window.location.assign("/settings");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "The business was not created.");
      setBusy(false);
    }
  }
  return (
    <Panel title="Set up your business">
      <form onSubmit={submit} className="flex max-w-md flex-col gap-4">
        <p className="text-sm text-ink-soft">You are not part of a business yet. Create one and you become its owner. Prices are in Sri Lankan rupees.</p>
        <Field label="Business name">{(id) => <Input id={id} value={name} onChange={(e) => setName(e.target.value)} maxLength={200} required />}</Field>
        {error && (
          <p role="alert" className="text-sm text-brick">
            {error}
          </p>
        )}
        <Button type="submit" variant="primary" busy={busy} disabled={name.trim().length < 2} className="self-start">
          Create business
        </Button>
      </form>
    </Panel>
  );
}

function Branches() {
  const toast = useToast();
  const isAdmin = useCan("admin");
  const branches = useBranches();
  const [form, setForm] = useState({ name: "", code: "", city: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function add(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (!/^[A-Za-z0-9._-]{1,50}$/.test(form.code)) return setError("Use a short code with letters and numbers, such as MTR.");
    setBusy(true);
    try {
      await apiSend("POST", "branches", { name: form.name, code: form.code.toUpperCase(), city: form.city || null });
      toast(`Added ${form.name}`);
      setForm({ name: "", code: "", city: "" });
      await branches.mutate();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "The branch was not added.");
    } finally {
      setBusy(false);
    }
  }

  async function toggle(id: string, active: boolean) {
    try {
      await apiSend("PATCH", `branches/${id}`, { is_active: active });
      await branches.mutate();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "That change was not saved.", "error");
    }
  }

  return (
    <Panel title="Branches" flush>
      {branches.error && (
        <div className="p-5">
          <ErrorNote error={branches.error} />
        </div>
      )}
      {!branches.data && !branches.error && <Loading />}
      {branches.data && (
        <Table caption="Branches">
          <thead>
            <tr>
              <Th>Code</Th>
              <Th>Name</Th>
              <Th>City</Th>
              <Th>Status</Th>
              {isAdmin && (
                <Th>
                  <span className="sr-only">Actions</span>
                </Th>
              )}
            </tr>
          </thead>
          <tbody>
            {branches.data.map((b) => (
              <tr key={b.id}>
                <Td className="font-medium">{b.code}</Td>
                <Td>{b.name}</Td>
                <Td>{b.city ?? "–"}</Td>
                <Td>
                  <Badge tone={b.is_active ? "healthy" : "neutral"}>{b.is_active ? "Open" : "Closed"}</Badge>
                </Td>
                {isAdmin && (
                  <Td align="right">
                    <Button size="sm" variant="quiet" onClick={() => toggle(b.id, !b.is_active)}>
                      {b.is_active ? "Mark closed" : "Reopen"}
                    </Button>
                  </Td>
                )}
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      {isAdmin && (
        <form onSubmit={add} className="grid gap-3 border-t border-grout-soft p-5 sm:grid-cols-[1fr_110px_1fr_auto] sm:items-end">
          <Field label="Branch name">
            {(id) => <Input id={id} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required maxLength={200} />}
          </Field>
          <Field label="Code">
            {(id) => <Input id={id} value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} required maxLength={50} />}
          </Field>
          <Field label="City">{(id) => <Input id={id} value={form.city} onChange={(e) => setForm({ ...form, city: e.target.value })} maxLength={100} />}</Field>
          <Button type="submit" busy={busy}>
            Add branch
          </Button>
          {error && (
            <p role="alert" className="text-sm text-brick sm:col-span-4">
              {error}
            </p>
          )}
        </form>
      )}
    </Panel>
  );
}

function Members() {
  const toast = useToast();
  const isAdmin = useCan("admin");
  const members = useApi<Member[]>("business/members");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("viewer");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function add(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await apiSend("POST", "business/members", { email, role });
      toast(`Added ${email} as ${role}`);
      setEmail("");
      await members.mutate();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "That person was not added.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel title="People" flush>
      {members.error && (
        <div className="p-5">
          <ErrorNote error={members.error} />
        </div>
      )}
      {!members.data && !members.error && <Loading />}
      {members.data && (
        <Table caption="Members">
          <thead>
            <tr>
              <Th>Name</Th>
              <Th>Email</Th>
              <Th>Role</Th>
            </tr>
          </thead>
          <tbody>
            {members.data.map((m) => (
              <tr key={m.user_id}>
                <Td className="font-medium">{m.full_name ?? "–"}</Td>
                <Td>{m.email ?? "–"}</Td>
                <Td>
                  <span className="capitalize">{m.role}</span>
                  <span className="block text-[12.5px] text-ink-faint">{ROLE_HELP[m.role]}</span>
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
      {isAdmin && (
        <form onSubmit={add} className="grid gap-3 border-t border-grout-soft p-5 sm:grid-cols-[1fr_180px_auto] sm:items-end">
          <Field label="Email" hint="They need to have signed in to ShelfSense once.">
            {(id) => <Input id={id} type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />}
          </Field>
          <Field label="Role">
            {(id) => (
              <Select id={id} value={role} onChange={(e) => setRole(e.target.value as Role)}>
                <option value="viewer">Viewer</option>
                <option value="manager">Manager</option>
                <option value="admin">Admin</option>
              </Select>
            )}
          </Field>
          <Button type="submit" busy={busy} className="sm:mb-[22px]">
            Add person
          </Button>
          {error && (
            <p role="alert" className="text-sm text-brick sm:col-span-3">
              {error}
            </p>
          )}
        </form>
      )}
    </Panel>
  );
}

export default function SettingsPage() {
  const { session, loading } = useSession();
  if (loading || !session) return <Loading />;
  return (
    <>
      <PageHeader
        title="Settings"
        lede={
          session.active
            ? `${session.active.business_name}. You are signed in as ${session.user.email ?? "a member"} with the ${session.active.role} role.`
            : undefined
        }
      />
      {session.active ? (
        <div className="flex flex-col gap-6">
          <Branches />
          <Members />
        </div>
      ) : (
        <CreateBusiness />
      )}
    </>
  );
}
