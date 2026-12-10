import { useState } from "react";
import type { FormEvent } from "react";
import { errorMessage } from "../api/http";
import { createUser, deleteUser, getUsers, saveAccess } from "../api/users";
import type { ManagedUser, UserAccess } from "../api/users";
import { useAuth } from "../context/AuthContext";
import { roleLabels } from "../lib/labels";
import { usePolling } from "../lib/polling";
import type { Role } from "../types/auth";

function AccountForm({ lines, account, own, onSaved, onDeleted }: {
  lines: Record<string, string>; account?: ManagedUser; own?: boolean; onSaved: () => void;
  onDeleted?: (account: ManagedUser) => void;
}) {
  const [role, setRole] = useState<Role>(account?.role ?? "operator");
  const [canForce, setCanForce] = useState(account?.can_force_segmentation ?? false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [confirmingDeletion, setConfirmingDeletion] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || confirmingDeletion) return;
    const form = event.currentTarget;
    const values = new FormData(form);
    const access: UserAccess = {
      role, can_force_segmentation: role === "operator" && canForce,
      line_ids: values.getAll("lines").map(String),
    };
    setBusy(true);
    setError("");
    setMessage("");
    try {
      if (account) await saveAccess(account.id, access);
      else {
        await createUser({ ...access, username: String(values.get("username")), password: String(values.get("password")) });
        form.reset();
        setRole("operator");
        setCanForce(false);
      }
      setMessage(account ? "Доступ сохранён." : "Пользователь создан.");
      onSaved();
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (busy || own || !account) return;
    setBusy(true);
    setError("");
    try {
      await deleteUser(account.id);
      setConfirmingDeletion(false);
      onDeleted?.(account);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="fields account-form" onSubmit={(event) => void submit(event)} aria-busy={busy}>
      <div className="filter-fields">
        {!account && <>
          <label>Логин<input name="username" required maxLength={80} autoComplete="off" /></label>
          <label>Пароль<input name="password" type="password" required minLength={8} maxLength={256} autoComplete="new-password" /></label>
        </>}
        <label>Роль
          <select value={role} disabled={own || busy} onChange={(event) => setRole(event.target.value as Role)}>
            {Object.entries(roleLabels).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </label>
      </div>
      <fieldset className="checks" disabled={busy}>
        <legend>Доступ к линиям</legend>
        {Object.entries(lines).map(([id, name]) => (
          <label className="check" key={id}>
            <input name="lines" type="checkbox" value={id} defaultChecked={account?.line_ids.includes(id)} />{name}
          </label>
        ))}
      </fieldset>
      {role === "operator" && <label className="check">
        <input type="checkbox" checked={canForce} disabled={busy} onChange={(event) => setCanForce(event.target.checked)} />
        Принудительная сегментация
      </label>}
      <div className="actions">
        <button type="submit" disabled={busy || confirmingDeletion}>
          {account ? "Сохранить доступ" : "Создать пользователя"}
        </button>
        {account && !own && !confirmingDeletion && (
          <button type="button" className="danger" disabled={busy} onClick={() => {
            setError("");
            setMessage("");
            setConfirmingDeletion(true);
          }}>Удалить аккаунт</button>
        )}
      </div>
      {account && confirmingDeletion && (
        <div>
          <p>Удалить аккаунт <strong>{account.username}</strong>? Пользователь потеряет доступ к системе.</p>
          <div className="actions">
            <button type="button" className="danger" disabled={busy} onClick={() => void remove()}>Подтвердить удаление</button>
            <button type="button" disabled={busy} onClick={() => {
              setError("");
              setConfirmingDeletion(false);
            }}>Отмена</button>
          </div>
        </div>
      )}
      {error && <p role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
    </form>
  );
}

function AdminDirectory({ userId }: { userId: string }) {
  const { data, error, refresh } = usePolling(getUsers, false);
  const [notice, setNotice] = useState("");
  return (
    <>
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {!data && !error && <p role="status">Загрузка…</p>}
      {data && <>
        <dl className="counts">
          <div><dt>Операторы</dt><dd>{data.users.filter(({ role }) => role === "operator").length}</dd></div>
          <div><dt>Инженеры</dt><dd>{data.users.filter(({ role }) => role === "engineer").length}</dd></div>
          <div><dt>Менеджеры</dt><dd>{data.users.filter(({ role }) => role === "manager").length}</dd></div>
          <div><dt>Администраторы</dt><dd>{data.users.filter(({ role }) => role === "admin").length}</dd></div>
        </dl>
        <div className="admin-grid">
          <section className="panel">
            <h2>Учётные записи</h2>
            {data.users.map((account) => (
              <details className="account-row" key={account.id}>
                <summary>
                  <strong>{account.username}</strong>
                  <span>{roleLabels[account.role]}</span>
                  <span className="muted line-count">Линий: {account.line_ids.length}</span>
                </summary>
                <AccountForm lines={data.lines} account={account} own={userId === account.id} onSaved={refresh}
                  onDeleted={(deleted) => { setNotice(`Аккаунт ${deleted.username} удалён.`); refresh(); }} />
              </details>
            ))}
          </section>
          <section className="panel">
            <h2>Новый пользователь</h2>
            <AccountForm lines={data.lines} onSaved={refresh} />
          </section>
        </div>
      </>}
    </>
  );
}

export function UsersPage() {
  const { user } = useAuth();
  return (
    <>
      <h1>Пользователи</h1>
      {user?.role === "admin" ? <AdminDirectory userId={user.id} /> : <p role="alert">Настройки пользователей доступны администратору.</p>}
    </>
  );
}
