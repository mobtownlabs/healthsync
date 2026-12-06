import { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { unwrap, type ApiClient } from '@/api/client';
import type { AdminUser, Role } from '@/api/types';
import { errorMessage, useApi } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import {
  AppText,
  Button,
  Card,
  DataTable,
  EmptyState,
  ErrorBanner,
  Screen,
  SectionHeader,
  StatusLight,
  TextField,
  FeedbackBanner,
  type Feedback,
} from '@/components/ui';
import { confirmAction } from '@/lib/confirm';
import { formatDate, formatDateTime } from '@/lib/format';
import { canSeeAdmin } from '@/navigation/tabs';
import { radius, space, useTheme } from '@/theme';

const ROLES: Role[] = ['owner', 'admin', 'member'];

async function loadAdmin(api: ApiClient) {
  const [users, invites, events] = await Promise.all([
    unwrap(api.GET('/api/v1/admin/users')),
    unwrap(api.GET('/api/v1/admin/invites')),
    unwrap(api.GET('/api/v1/admin/events')),
  ]);
  return { users, invites, events };
}

export default function AdminScreen() {
  const { me } = useAuth();
  // The account loads after sign-in. Wait for it rather than turning an admin away.
  if (!me) return <Screen title="Admin" loading />;
  if (!canSeeAdmin(me)) {
    return (
      <Screen title="Admin">
        <EmptyState
          title="Owners and admins only"
          message="Your account cannot manage other accounts."
        />
      </Screen>
    );
  }
  return <AdminContent />;
}

function AdminContent() {
  const { api } = useAuth();
  const { data, error, loading, refreshing, reload } = useApi(loadAdmin);
  const [feedback, setFeedback] = useState<Feedback>(null);
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviting, setInviting] = useState(false);

  async function act(run: () => Promise<string>) {
    setFeedback(null);
    try {
      setFeedback({ ok: true, message: await run() });
      await reload();
    } catch (err) {
      setFeedback({ ok: false, message: errorMessage(err) });
    }
  }

  async function invite() {
    setInviting(true);
    await act(async () => {
      const res = await unwrap(
        api.POST('/api/v1/admin/invites', { body: { email: inviteEmail.trim() } }),
      );
      setInviteEmail('');
      return linkMessage('Invite', res);
    });
    setInviting(false);
  }

  return (
    <Screen
      title="Admin"
      subtitle="People, invites and the account log."
      loading={loading && !data}
      refreshing={refreshing}
      onRefresh={() => reload({ refreshing: true })}
    >
      {error ? <ErrorBanner message={error} onRetry={() => reload()} /> : null}
      <FeedbackBanner value={feedback} />
      {data ? (
        <>
          <SectionHeader title="People" />
          <View style={styles.list}>
            {data.users.map((u) => (
              <UserCard key={u.id} user={u} api={api} act={act} />
            ))}
          </View>

          <SectionHeader title="Invites" />
          <Card>
            <TextField
              label="Email (optional)"
              value={inviteEmail}
              onChangeText={setInviteEmail}
              autoCapitalize="none"
              keyboardType="email-address"
              hint="With an email the invite is sent when email is set up. Without one you get a link to pass on."
            />
            <Button title="Create invite" onPress={invite} loading={inviting} />
          </Card>
          {data.invites.length ? (
            data.invites.map((i) => (
              <Card key={i.id}>
                <AppText bold>{i.email || 'Open invite'}</AppText>
                <AppText variant="small" tone="secondary">
                  Expires {formatDateTime(i.expires)}
                </AppText>
                <Button
                  title="Cancel invite"
                  variant="link"
                  onPress={() =>
                    act(async () => {
                      const res = await unwrap(
                        api.DELETE('/api/v1/admin/invites/{invite_id}', {
                          params: { path: { invite_id: i.id } },
                        }),
                      );
                      return res.message;
                    })
                  }
                />
              </Card>
            ))
          ) : (
            <AppText variant="small" tone="secondary">
              No invites waiting.
            </AppText>
          )}

          <SectionHeader title="Account log" />
          {data.events.length ? (
            <DataTable
              rows={data.events}
              columns={[
                { key: 'at', label: 'When', render: (e) => formatDateTime(e.at), width: 170 },
                { key: 'actor_email', label: 'By', width: 200 },
                { key: 'action', label: 'Action', width: 140 },
                { key: 'target_email', label: 'Account', width: 200 },
                { key: 'detail', label: 'Detail', width: 260 },
              ]}
            />
          ) : (
            <AppText variant="small" tone="secondary">
              Nothing logged yet.
            </AppText>
          )}
        </>
      ) : null}
    </Screen>
  );
}

function linkMessage(what: string, res: { sent_to: string | null; link: string | null }): string {
  if (res.sent_to) return `${what} sent to ${res.sent_to}.`;
  if (res.link) return `${what} link, valid for a limited time. Pass it on privately. ${res.link}`;
  return `${what} created.`;
}

function UserCard({
  user,
  api,
  act,
}: {
  user: AdminUser;
  api: ApiClient;
  act: (run: () => Promise<string>) => Promise<void>;
}) {
  const theme = useTheme();
  const [confirmEmail, setConfirmEmail] = useState('');
  const [showDelete, setShowDelete] = useState(false);
  const path = { params: { path: { user_id: String(user.id) } } };

  return (
    <Card>
      <View style={styles.head}>
        <View style={styles.grow}>
          <AppText bold>{user.name || user.email}</AppText>
          {user.name ? (
            <AppText variant="small" tone="secondary">
              {user.email}
            </AppText>
          ) : null}
        </View>
        <StatusLight
          level={user.dormant ? 'off' : 'ok'}
          label={user.dormant ? 'Dormant' : 'Active'}
          prefix={user.email}
        />
      </View>
      <AppText variant="small" tone="secondary">
        {user.role[0]?.toUpperCase()}
        {user.role.slice(1)}
        {user.created_at ? ` since ${formatDate(user.created_at)}` : ''}
      </AppText>
      {user.can_change_role ? (
        <View style={styles.chips} accessibilityRole="radiogroup" accessibilityLabel="Role">
          {ROLES.map((r) => {
            const on = user.role === r;
            return (
              <Pressable
                key={r}
                accessibilityRole="radio"
                accessibilityState={{ checked: on }}
                onPress={() =>
                  on
                    ? undefined
                    : act(async () => {
                        await unwrap(
                          api.PUT('/api/v1/admin/users/{user_id}/role', {
                            ...path,
                            body: { role: r },
                          }),
                        );
                        return `${user.email} is now ${r === 'admin' ? 'an' : 'a'} ${r}.`;
                      })
                }
                style={[
                  styles.chip,
                  {
                    borderColor: on ? theme.series : theme.inputBorder,
                    backgroundColor: on ? theme.series : 'transparent',
                  },
                ]}
              >
                <AppText variant="small" tone={on ? 'onAccent' : 'default'}>
                  {r}
                </AppText>
              </Pressable>
            );
          })}
        </View>
      ) : null}
      {user.can_manage ? (
        <View style={styles.actions}>
          {user.dormant ? (
            <Button
              title="Reactivate"
              variant="secondary"
              onPress={() =>
                act(async () => {
                  await unwrap(api.POST('/api/v1/admin/users/{user_id}/reactivate', path));
                  return `${user.email} is active again.`;
                })
              }
            />
          ) : (
            <Button
              title="Make dormant"
              variant="secondary"
              onPress={async () => {
                const sure = await confirmAction(
                  'Make this account dormant?',
                  `${user.email} will not be able to sign in, sync or use Claude. Their data is kept.`,
                  'Make dormant',
                );
                if (sure) {
                  await act(async () => {
                    await unwrap(api.POST('/api/v1/admin/users/{user_id}/dormant', path));
                    return `${user.email} is dormant.`;
                  });
                }
              }}
            />
          )}
          <Button
            title="Reset link"
            variant="secondary"
            onPress={() =>
              act(async () =>
                linkMessage(
                  'Password reset',
                  await unwrap(api.POST('/api/v1/admin/users/{user_id}/reset-link', path)),
                ),
              )
            }
          />
          <Button title="Delete" variant="link" onPress={() => setShowDelete((v) => !v)} />
        </View>
      ) : null}
      {showDelete ? (
        <View style={styles.deleteBox}>
          <TextField
            label={`Type ${user.email} to confirm`}
            value={confirmEmail}
            onChangeText={setConfirmEmail}
            autoCapitalize="none"
          />
          <Button
            title="Delete account and data"
            variant="danger"
            disabled={confirmEmail.trim().toLowerCase() !== user.email.toLowerCase()}
            onPress={() =>
              act(async () => {
                const res = await unwrap(
                  api.POST('/api/v1/admin/users/{user_id}/delete', {
                    ...path,
                    body: { email: confirmEmail.trim() },
                  }),
                );
                return res.message;
              })
            }
          />
        </View>
      ) : null}
    </Card>
  );
}

const styles = StyleSheet.create({
  list: { gap: space.md },
  head: { flexDirection: 'row', alignItems: 'center', gap: space.md, flexWrap: 'wrap' },
  grow: { flex: 1, minWidth: 160 },
  chips: { flexDirection: 'row', gap: space.sm, flexWrap: 'wrap' },
  chip: {
    borderWidth: 1,
    borderRadius: radius.pill,
    paddingHorizontal: space.md,
    paddingVertical: space.xs,
    minHeight: 36,
    justifyContent: 'center',
  },
  actions: { flexDirection: 'row', gap: space.sm, flexWrap: 'wrap', alignItems: 'center' },
  deleteBox: { gap: space.sm },
});
