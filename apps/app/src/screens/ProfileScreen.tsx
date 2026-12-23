import { useState } from 'react';
import { Platform, Pressable, StyleSheet, View } from 'react-native';

import { unwrap } from '@/api/client';
import type { Me, ProfilePatch } from '@/api/types';
import { errorMessage } from '@/api/useApi';
import { useAuth } from '@/auth/AuthProvider';
import {
  AppText,
  Button,
  Card,
  Screen,
  SectionHeader,
  TextField,
  FeedbackBanner,
  type Feedback,
} from '@/components/ui';
import { TimezonePicker } from '@/components/TimezonePicker';
import { confirmAction } from '@/lib/confirm';
import { exportMyData } from '@/lib/exportData';
import { openPasskeysPage } from '@/lib/passkeys';
import { radius, space, useTheme } from '@/theme';

const SEXES: { value: '' | 'female' | 'male'; label: string }[] = [
  { value: '', label: 'Not set' },
  { value: 'female', label: 'Female' },
  { value: 'male', label: 'Male' },
];

export default function ProfileScreen() {
  const { me, reloadMe, signOut } = useAuth();
  return (
    <Screen title="Profile" subtitle={me ? `${me.email} · ${me.role}` : undefined} loading={!me}>
      {me ? (
        <>
          {/* Keyed on the saved values, so the form starts over from them after each save. */}
          <ProfileForm key={JSON.stringify(me)} me={me} onSaved={reloadMe} />
          <PasskeysCard />
          <PasswordForm />
          <ApiKeyForm hasKey={me.has_api_key} onSaved={reloadMe} />
          <YourData me={me} />
          <SectionHeader title="Session" />
          <Button title="Sign out" variant="secondary" onPress={() => void signOut()} />
        </>
      ) : null}
    </Screen>
  );
}

function ProfileForm({ me, onSaved }: { me: Me; onSaved: () => Promise<void> }) {
  const { api } = useAuth();
  const theme = useTheme();
  const [name, setName] = useState(me.name);
  const [sex, setSex] = useState(me.sex);
  const [birthDate, setBirthDate] = useState(me.birth_date);
  const [height, setHeight] = useState(me.height_cm ? String(me.height_cm) : '');
  const [timezone, setTimezone] = useState(me.timezone);
  const [medications, setMedications] = useState(me.medications);
  const [aliases, setAliases] = useState(me.drug_aliases);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>(null);

  async function save() {
    setFeedback(null);
    const heightCm = height.trim() ? Number(height) : 0;
    if (Number.isNaN(heightCm)) {
      setFeedback({ ok: false, message: 'Height must be a number of centimetres.' });
      return;
    }
    const body: ProfilePatch = {
      name: name.trim(),
      sex: sex as ProfilePatch['sex'],
      birth_date: birthDate.trim(),
      height_cm: heightCm,
      timezone: timezone.trim(),
      medications,
      drug_aliases: aliases,
    };
    setBusy(true);
    try {
      await unwrap(api.PATCH('/api/v1/me', { body }));
      await onSaved();
      setFeedback({ ok: true, message: 'Profile saved.' });
    } catch (err) {
      setFeedback({ ok: false, message: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <AppText variant="subheading">About you</AppText>
      <AppText variant="small" tone="secondary">
        Sex, birth date and height personalise the healthy ranges on the charts.
      </AppText>
      <TextField label="Name" value={name} onChangeText={setName} autoComplete="name" />
      <View style={styles.field}>
        <AppText variant="small" bold>
          Sex
        </AppText>
        <View style={styles.chips} accessibilityRole="radiogroup">
          {SEXES.map((s) => {
            const on = sex === s.value;
            return (
              <Pressable
                key={s.value || 'none'}
                onPress={() => setSex(s.value)}
                accessibilityRole="radio"
                accessibilityState={{ checked: on }}
                style={[
                  styles.chip,
                  {
                    borderColor: on ? theme.series : theme.inputBorder,
                    backgroundColor: on ? theme.series : 'transparent',
                  },
                ]}
              >
                <AppText variant="small" tone={on ? 'onAccent' : 'default'}>
                  {s.label}
                </AppText>
              </Pressable>
            );
          })}
        </View>
      </View>
      <TextField
        label="Birth date"
        value={birthDate}
        onChangeText={setBirthDate}
        hint="YYYY-MM-DD"
        autoCapitalize="none"
      />
      <TextField
        label="Height in cm"
        value={height}
        onChangeText={setHeight}
        keyboardType="decimal-pad"
      />
      <TimezonePicker value={timezone} onChange={setTimezone} />
      <TextField
        label="Medications"
        value={medications}
        onChangeText={setMedications}
        hint="Comma-separated. They appear as quick choices on the Doses screen."
        multiline
      />
      <TextField
        label="Drug aliases"
        value={aliases}
        onChangeText={setAliases}
        hint="Alias=standard name pairs, comma-separated, so both names count as one drug."
        multiline
        autoCapitalize="none"
      />
      <FeedbackBanner value={feedback} />
      <Button title="Save profile" onPress={save} loading={busy} />
    </Card>
  );
}

/**
 * Passkeys are managed on the website's page, in the secure browser sheet. The web build has no
 * sheet to open (it would replace the person's own website session), so it shows nothing.
 */
function PasskeysCard() {
  const { api } = useAuth();
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>(null);
  if (Platform.OS === 'web') return null;

  async function manage() {
    setFeedback(null);
    setBusy(true);
    try {
      // Closing the sheet, or Back to the app, both land here on Profile with nothing to say.
      await openPasskeysPage(api);
    } catch (err) {
      setFeedback({ ok: false, message: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <SectionHeader title="Sign-in" />
      <Card>
        <AppText variant="subheading">Passkeys</AppText>
        <AppText variant="small" tone="secondary">
          Sign in with Face ID, a fingerprint or your device PIN instead of a password. Passkeys are
          managed in a secure browser page.
        </AppText>
        <FeedbackBanner value={feedback} />
        <Button title="Manage passkeys" variant="secondary" onPress={manage} loading={busy} />
      </Card>
    </>
  );
}

function PasswordForm() {
  const { api } = useAuth();
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [again, setAgain] = useState('');
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>(null);

  async function save() {
    setFeedback(null);
    setBusy(true);
    try {
      const res = await unwrap(
        api.POST('/api/v1/me/password', {
          body: { current_password: current, new_password: next, new_password_again: again },
        }),
      );
      setCurrent('');
      setNext('');
      setAgain('');
      setFeedback({ ok: true, message: res.message });
    } catch (err) {
      setFeedback({ ok: false, message: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <AppText variant="subheading">Password</AppText>
      <AppText variant="small" tone="secondary">
        Changing it signs out your other devices. This one stays signed in.
      </AppText>
      <TextField
        label="Current password"
        value={current}
        onChangeText={setCurrent}
        secureTextEntry
        autoComplete="current-password"
      />
      <TextField
        label="New password"
        value={next}
        onChangeText={setNext}
        secureTextEntry
        autoComplete="new-password"
      />
      <TextField
        label="New password again"
        value={again}
        onChangeText={setAgain}
        secureTextEntry
        autoComplete="new-password"
      />
      <FeedbackBanner value={feedback} />
      <Button title="Change password" onPress={save} loading={busy} />
    </Card>
  );
}

function ApiKeyForm({ hasKey, onSaved }: { hasKey: boolean; onSaved: () => Promise<void> }) {
  const { api } = useAuth();
  const [key, setKey] = useState('');
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>(null);

  async function save() {
    setFeedback(null);
    setBusy(true);
    try {
      const res = await unwrap(api.PUT('/api/v1/me/api-key', { body: { api_key: key.trim() } }));
      setKey('');
      setFeedback({ ok: true, message: res.message });
      await onSaved();
    } catch (err) {
      setFeedback({ ok: false, message: errorMessage(err) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <AppText variant="subheading">Anthropic API key</AppText>
      <AppText variant="small" tone="secondary">
        {hasKey
          ? 'A key is saved. It groups your meals into foods. Paste a new one to replace it.'
          : 'No key saved. Meal grouping needs one.'}
      </AppText>
      <TextField
        label={hasKey ? 'New API key' : 'API key'}
        value={key}
        onChangeText={setKey}
        secureTextEntry
        autoCapitalize="none"
        autoCorrect={false}
        hint="Checked with Anthropic before it is saved."
      />
      <FeedbackBanner value={feedback} />
      <Button title={hasKey ? 'Replace key' : 'Save key'} onPress={save} loading={busy} />
    </Card>
  );
}

function YourData({ me }: { me: Me }) {
  const { api, session } = useAuth();
  const [exporting, setExporting] = useState(false);
  const [exportFeedback, setExportFeedback] = useState<Feedback>(null);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [deleting, setDeleting] = useState(false);
  const [deleteFeedback, setDeleteFeedback] = useState<Feedback>(null);

  async function runExport() {
    setExportFeedback(null);
    setExporting(true);
    try {
      setExportFeedback({ ok: true, message: await exportMyData(session) });
    } catch (err) {
      setExportFeedback({
        ok: false,
        message: err instanceof Error && err.message ? err.message : errorMessage(err),
      });
    } finally {
      setExporting(false);
    }
  }

  async function runDelete() {
    setDeleteFeedback(null);
    if (email.trim().toLowerCase() !== me.email.toLowerCase()) {
      setDeleteFeedback({ ok: false, message: 'Type your account email to confirm.' });
      return;
    }
    const sure = await confirmAction(
      'Delete your account?',
      'This deletes your account and all of its data on the server. It cannot be undone.',
      'Delete everything',
    );
    if (!sure) return;
    setDeleting(true);
    try {
      await unwrap(api.POST('/api/v1/me/delete', { body: { email: email.trim(), password } }));
      // Every session ended on the server. Forget the tokens here too.
      await session.expire();
    } catch (err) {
      setDeleteFeedback({ ok: false, message: errorMessage(err) });
      setDeleting(false);
    }
  }

  return (
    <>
      <SectionHeader title="Your data" />
      <Card>
        <AppText variant="subheading">Export</AppText>
        <AppText variant="small" tone="secondary">
          Everything stored for you, as a zip with one CSV per table and your profile.
        </AppText>
        <FeedbackBanner value={exportFeedback} />
        <Button
          title="Export my data"
          variant="secondary"
          onPress={runExport}
          loading={exporting}
        />
      </Card>
      <Card>
        <AppText variant="subheading">Delete account</AppText>
        <AppText variant="small" tone="secondary">
          Deletes your account and all of its data, and signs you out everywhere, Claude included.
          Export first if you want a copy.
        </AppText>
        <TextField
          label="Type your email to confirm"
          value={email}
          onChangeText={setEmail}
          autoCapitalize="none"
          keyboardType="email-address"
        />
        <TextField
          label="Password"
          value={password}
          onChangeText={setPassword}
          secureTextEntry
          autoComplete="current-password"
        />
        <FeedbackBanner value={deleteFeedback} />
        <Button title="Delete my account" variant="danger" onPress={runDelete} loading={deleting} />
      </Card>
    </>
  );
}

const styles = StyleSheet.create({
  field: { gap: space.xs },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: space.sm },
  chip: {
    borderWidth: 1,
    borderRadius: radius.pill,
    paddingHorizontal: space.md,
    paddingVertical: space.xs,
    minHeight: 36,
    justifyContent: 'center',
  },
});
