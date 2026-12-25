import React, { useRef, useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Dismiss16Regular, ErrorCircle20Regular, ImageAdd20Regular } from '@fluentui/react-icons';
import FilePicker from '@/components/assignments/FilePicker';
import { MessageBar } from '@/components/attendance-admin/shared';
import { Checkbox, DateField, NumberField, SelectField } from '@/components/fluent/fields';
import { fileSize } from '@/components/materials/files';
import PhotoRules from '@/components/students/PhotoRules';
import { PhotoFrame } from '@/components/students/StudentPhoto';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { api, type ApplicationPerson, type OpenAdmissions } from '@/integrations/api/client';
import { readPhoto } from '@/lib/photo';
import Field from './Field';
import { isEmail, isPhone, longDate } from './format';

type TextName = Exclude<keyof ApplicationPerson, 'completed_year' | 'date_of_birth'>;
type FieldName = keyof ApplicationPerson | 'faculty_id' | 'photo' | 'files' | 'agreed';

const EMPTY: Record<TextName | 'date_of_birth', string> = {
  full_name: '', email: '', phone_number: '', date_of_birth: '', address: '', guardian_name: '', guardian_phone: '',
  school: '', qualification: '', grade: '',
};
const LENGTHS: Record<TextName, number> = {
  full_name: 255, email: 254, phone_number: 20, address: 300, guardian_name: 255, guardian_phone: 20, school: 255, qualification: 100, grade: 50,
};

interface ApplyFormProps {
  offer: OpenAdmissions;
  onDone: (sent: { reference: string; email: string; emailed: boolean }) => void;
}

const ApplyForm: React.FC<ApplyFormProps> = ({ offer, onDone }) => {
  const [roundId, setRoundId] = useState(offer.rounds[0].id);
  const [facultyId, setFacultyId] = useState<number | null>(null);
  const [person, setPerson] = useState(EMPTY);
  const [year, setYear] = useState<number | null>(null);
  const [photo, setPhoto] = useState<string>();
  const [files, setFiles] = useState<File[]>([]);
  const [agreed, setAgreed] = useState(false);
  const [errors, setErrors] = useState<Partial<Record<FieldName, string>>>({});
  const photoPicker = useRef<HTMLInputElement>(null);
  const round = offer.rounds.find((r) => r.id === roundId) ?? offer.rounds[0];
  const megabytes = Math.round(offer.max_file_size / 1048576);

  const clear = (name: FieldName) => setErrors((e) => ({ ...e, [name]: undefined }));
  const fail = (name: FieldName, message: string) => setErrors((e) => ({ ...e, [name]: message }));

  const send = useMutation({
    mutationFn: async () => {
      const picture = await (await fetch(photo ?? '')).blob();
      return api.admissions.apply(
        { ...person, email: person.email.trim(), completed_year: year ?? 0, round_id: round.id, faculty_id: facultyId ?? 0, agreed: true },
        picture,
        files,
      );
    },
    onSuccess: ({ reference, emailed }) => onDone({ reference, emailed, email: person.email.trim() }),
  });

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const found: typeof errors = {};
    (Object.keys(EMPTY) as (keyof typeof EMPTY)[]).forEach((name) => {
      if (!person[name].trim()) found[name] = 'Fill this in';
    });
    if (!found.email && !isEmail(person.email)) found.email = 'Check the email address';
    if (!found.phone_number && !isPhone(person.phone_number)) found.phone_number = 'Check the phone number';
    if (!found.guardian_phone && !isPhone(person.guardian_phone)) found.guardian_phone = 'Check the phone number';
    if (!facultyId) found.faculty_id = 'Choose what you want to study';
    if (!year) found.completed_year = 'Fill this in';
    if (!photo) found.photo = 'Add your photo';
    if (files.length === 0) found.files = 'Add your certificate or mark sheet';
    if (!agreed) found.agreed = 'You need to agree to apply';
    setErrors(found);
    const first = Object.keys(found)[0];
    if (first) document.getElementById(`apply-${first}`)?.focus();
    else send.mutate();
  };

  const text = (name: TextName, label: string, props: React.ComponentProps<typeof Input> = {}, className?: string) => (
    <Field id={`apply-${name}`} label={label} error={errors[name]} className={className}>
      <Input
        id={`apply-${name}`}
        value={person[name]}
        maxLength={LENGTHS[name]}
        aria-invalid={!!errors[name]}
        aria-describedby={errors[name] ? `apply-${name}-error` : undefined}
        onChange={(e) => {
          setPerson((p) => ({ ...p, [name]: e.target.value }));
          clear(name);
        }}
        {...props}
      />
    </Field>
  );

  const choosePhoto = async (file: File) => {
    try {
      setPhoto(await readPhoto(file));
      clear('photo');
    } catch (error) {
      fail('photo', (error as Error).message);
    }
  };
  const addFiles = (chosen: File[]) => {
    const large = chosen.find((f) => f.size > offer.max_file_size);
    if (large) fail('files', `${large.name} is larger than ${megabytes} MB.`);
    else if (files.length + chosen.length > offer.max_files) fail('files', `You can add at most ${offer.max_files} files.`);
    else {
      setFiles((f) => [...f, ...chosen]);
      clear('files');
    }
  };

  return (
    <form noValidate className="space-y-4" onSubmit={submit}>
      <Card className="space-y-4 p-5">
        <h2 className="text-section-title text-text-primary">What you want to study</h2>
        <div className="grid gap-4 sm:grid-cols-2">
          {offer.rounds.length > 1 && (
            <Field id="apply-round" label="Admission round">
              <SelectField
                id="apply-round"
                value={roundId}
                options={offer.rounds.map((r) => ({ value: r.id, label: r.name }))}
                onChange={(value) => {
                  setRoundId(Number(value));
                  setFacultyId(null);
                }}
              />
            </Field>
          )}
          <Field id="apply-faculty_id" label="Faculty" error={errors.faculty_id}>
            <SelectField
              id="apply-faculty_id"
              value={facultyId}
              placeholder="Choose a faculty"
              aria-invalid={!!errors.faculty_id}
              aria-describedby={errors.faculty_id ? 'apply-faculty_id-error' : undefined}
              options={round.faculties.map((f) => ({ value: f.id, label: f.name }))}
              onChange={(value) => {
                setFacultyId(Number(value));
                clear('faculty_id');
              }}
            />
          </Field>
        </div>
        <p className="text-body text-text-secondary">
          {round.name}: apply until {longDate(round.closes_on)}. Classes start on {longDate(round.starts_on)}.
        </p>
        {round.instructions && (
          <p className="whitespace-pre-line break-words rounded-md bg-surface-subtle p-3 text-body text-text-primary">{round.instructions}</p>
        )}
      </Card>

      <Card className="space-y-4 p-5">
        <h2 className="text-section-title text-text-primary">About you</h2>
        <div className="grid gap-4 sm:grid-cols-2">
          {text('full_name', 'Full name, as on your certificates', { autoComplete: 'name' }, 'sm:col-span-2')}
          {text('email', 'Email', { type: 'email', autoComplete: 'email' })}
          {text('phone_number', 'Phone', { type: 'tel', autoComplete: 'tel' })}
          <Field id="apply-date_of_birth" label="Date of birth" error={errors.date_of_birth}>
            <DateField
              id="apply-date_of_birth"
              value={person.date_of_birth}
              placeholder="Choose or type, like 2008-04-25"
              aria-invalid={!!errors.date_of_birth}
              aria-describedby={errors.date_of_birth ? 'apply-date_of_birth-error' : undefined}
              onChange={(value) => {
                setPerson((p) => ({ ...p, date_of_birth: value }));
                clear('date_of_birth');
              }}
            />
          </Field>
          {text('address', 'Address', { autoComplete: 'street-address' })}
          {text('guardian_name', "Parent or guardian's name")}
          {text('guardian_phone', "Parent or guardian's phone", { type: 'tel' })}
        </div>
      </Card>

      <Card className="space-y-4 p-5">
        <h2 className="text-section-title text-text-primary">Your last school</h2>
        <div className="grid gap-4 sm:grid-cols-2">
          {text('school', 'School or college', {}, 'sm:col-span-2')}
          {text('qualification', 'Qualification', { placeholder: 'For example +2 Science' }, 'sm:col-span-2')}
          {text('grade', 'Final grade', { placeholder: 'For example 3.6 GPA or 78%' })}
          <Field id="apply-completed_year" label="Year you finished" error={errors.completed_year}>
            <NumberField
              id="apply-completed_year"
              value={year}
              aria-invalid={!!errors.completed_year}
              aria-describedby={errors.completed_year ? 'apply-completed_year-error' : undefined}
              onChange={(value) => {
                setYear(value);
                clear('completed_year');
              }}
            />
          </Field>
        </div>
        <div className="space-y-2">
          <p className="text-body-strong text-text-primary">Certificates and mark sheets</p>
          <p className="text-caption text-text-muted">
            Up to {offer.max_files} files ({offer.file_types.join(', ')}), at most {megabytes} MB each.
          </p>
          {files.length > 0 && (
            <ul className="divide-y divide-border-subtle rounded-md border border-border-subtle">
              {files.map((file, i) => (
                <li key={`${file.name}-${i}`} className="flex items-center gap-3 px-3 py-2">
                  <span className="min-w-0 flex-1 break-all text-body text-text-primary">{file.name}</span>
                  <span className="shrink-0 text-caption text-text-muted">{fileSize(file.size)}</span>
                  <Button type="button" variant="ghost" size="sm" aria-label={`Remove ${file.name}`} onClick={() => setFiles((f) => f.filter((_, j) => j !== i))}>
                    <Dismiss16Regular aria-hidden />
                  </Button>
                </li>
              ))}
            </ul>
          )}
          <FilePicker
            label="Add files"
            multiple
            types={offer.file_types}
            disabled={files.length >= offer.max_files}
            onChoose={addFiles}
            onError={(message) => fail('files', message)}
          />
          {errors.files && <p className="text-caption text-status-error">{errors.files}</p>}
        </div>
      </Card>

      <Card className="space-y-4 p-5">
        <h2 className="text-section-title text-text-primary">Your photo</h2>
        <div className="flex flex-col gap-4 sm:flex-row">
          <div className="flex shrink-0 items-center gap-3 sm:w-36 sm:flex-col sm:items-stretch">
            <PhotoFrame src={photo} alt="Your photo" className="sm:h-44 sm:w-36" />
            {/* Opens the system's file window; the browser's own file control is never shown */}
            <input
              ref={photoPicker}
              type="file"
              accept="image/*"
              className="hidden"
              aria-label="Your photo"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) void choosePhoto(file);
                e.target.value = ''; // so the same file can be chosen again
              }}
            />
            <Button id="apply-photo" type="button" variant="outline" onClick={() => photoPicker.current?.click()}>
              <ImageAdd20Regular aria-hidden /> {photo ? 'Change photo' : 'Choose a photo'}
            </Button>
          </div>
          <div className="min-w-0 flex-1 space-y-2">
            <PhotoRules applicant />
            {errors.photo && <p className="text-caption text-status-error">{errors.photo}</p>}
          </div>
        </div>
      </Card>

      <Card className="space-y-4 p-5">
        <div>
          <Checkbox
            id="apply-agreed"
            checked={agreed}
            label="What I wrote is true, and the university may keep and use it, with my photo and documents, to decide on my application."
            onChange={(_, data) => {
              setAgreed(!!data.checked);
              clear('agreed');
            }}
          />
          {errors.agreed && <p className="text-caption text-status-error">{errors.agreed}</p>}
        </div>
        <div aria-live="polite">
          {send.isError && <MessageBar tone="error" icon={<ErrorCircle20Regular />}>{send.error.message}</MessageBar>}
          {!send.isError && Object.values(errors).some(Boolean) && <p className="text-body text-status-error">Some answers are missing or wrong. They are marked above.</p>}
        </div>
        <Button type="submit" size="lg" disabled={send.isPending}>{send.isPending ? 'Sending…' : 'Send application'}</Button>
      </Card>
    </form>
  );
};

export default ApplyForm;
