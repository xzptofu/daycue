import { computed, DestroyRef, inject, Injectable, signal } from '@angular/core';
import { IS_ELECTRON } from '../../app.constants';
import { LanguageService } from '../../core/language/language.service';
import { lsGetBoolean, lsGetItem, lsSetItem } from '../../util/ls-util';

export type Source = 'off' | 'native';
interface ModelChoice {
  id: string;
  name: string;
  efforts?: string[];
  default?: string;
}
interface AnalysisJob {
  status: string;
  error?: string;
  model?: string;
  effort?: string;
  attempts?: number;
  due?: number;
}
interface Pipeline {
  counts: Record<string, number>;
  paused: string;
  minutes: number;
  automatic: boolean;
  total: number;
  inputs: number | null;
  outputs: number | null;
  known: number;
  calls: {
    stamp: string;
    model: string;
    effort: string;
    ms: number;
    error: string;
    inputs: number | null;
    outputs: number | null;
  }[];
}
export interface Suggestion {
  job: AnalysisJob;
  eligible: boolean;
  id: string;
  title: string;
  sender: string;
  subject: string;
  summary: string;
  reason: string;
  address: string;
  category: string;
  method: string;
  state: string;
  thread: string;
  stamp: string;
}
interface Snapshot {
  context: { saved: boolean; enabled: boolean; invalid: boolean };
  pipeline: Pipeline;
  enqueued?: number;
  mails: Suggestion[];
  accounts: { id: string; name: string; signed: boolean; granted: boolean }[];
  boxes: {
    id: string;
    email: string;
    enabled: boolean;
    blocked: string[];
    warning?: string;
    received: number;
    importing?: number;
    synced?: string;
  }[];
  selection: {
    provider: string;
    uid?: string;
    model?: string;
    effort?: string;
    mailboxes?: string[];
  };
  event?: { seq: string; key: string };
  configured: boolean;
  engine: string;
  today: string;
  synced: string;
  syncing: boolean;
  warning: string;
}
interface Reply {
  error?: string;
  value?: Snapshot & {
    models?: ModelChoice[];
    sample?: { summary: string };
  };
}
const SOURCE = 'daycue.source';
const BRIEF = 'daycue.brief';
const OPEN = 'daycue.openBrief';

export const taskIdForMail = (id: string): string => {
  if (!/^[a-f0-9]{64}$/.test(id)) throw new Error('Invalid source');
  return 'dc_' + id.slice(0, 32);
};

@Injectable({ providedIn: 'root' })
export class DaycueService {
  private readonly _language = inject(LanguageService);
  private readonly _destroy = inject(DestroyRef);
  private _timer?: ReturnType<typeof setInterval>;
  private _event = '';
  readonly available = IS_ELECTRON && !!window.ea.daycue;
  readonly source = signal<Source>(this.available ? this._savedSource() : 'off');
  readonly visible = signal(lsGetBoolean(BRIEF, true));
  readonly expanded = signal(lsGetBoolean(OPEN, false));
  readonly data = signal<Snapshot | null>(null);
  readonly error = signal('');
  readonly status = signal('');
  readonly busy = signal(false);
  readonly mails = computed(() => this.data()?.mails || []);
  readonly pending = computed(() => this.mails().filter((m) => m.state === 'pending'));
  readonly received = computed(
    () => this.mails().filter((m) => m.stamp.startsWith(this.data()?.today || '')).length,
  );
  readonly models = signal<ModelChoice[]>([]);
  readonly sample = signal('');

  private _savedSource(): Source {
    const value = lsGetItem(SOURCE);
    return value === 'native' ? value : 'off';
  }
  start(): void {
    if (this._timer || !this.available) return;
    if (this.source() !== 'off') void this.run('source');
    this._timer = setInterval(() => {
      if (this.source() !== 'off' && !this.busy()) void this.run('snapshot');
    }, 3000);
    this._destroy.onDestroy(() => clearInterval(this._timer));
  }
  toggleBrief(): void {
    this.expanded.update((v) => !v);
    lsSetItem(OPEN, this.expanded());
  }
  toggleVisibility(): void {
    this.visible.update((v) => !v);
    lsSetItem(BRIEF, this.visible());
  }
  async select(mode: Source): Promise<void> {
    if (this.busy() || !this.available) return;
    this.data.set(null);
    this.models.set([]);
    this.status.set('');
    this.sample.set('');
    this.source.set(mode);
    lsSetItem(SOURCE, mode);
    await this.run(mode === 'off' ? 'stop' : 'source');
  }
  async run(action: string, fields: Record<string, unknown> = {}): Promise<boolean> {
    if (!this.available || this.busy()) return false;
    this.busy.set(true);
    if (action !== 'snapshot') this.status.set('');
    try {
      const lang: string = this._language.currentLanguage();
      const language =
        lang === 'zh'
          ? 'zh-CN'
          : lang === 'zh-tw'
            ? 'zh-TW'
            : lang === 'ja'
              ? 'ja'
              : 'en';
      const reply = (await window.ea.daycue({
        action,
        source: this.source(),
        language,
        ...fields,
      })) as Reply;
      if (reply.error) {
        this.error.set(reply.error);
        return false;
      }
      if (action !== 'snapshot' || this.error() === 'unavailable') this.error.set('');
      const value = reply.value;
      if (value?.mails) {
        this.data.set(value);
        if (value.event && value.event.seq !== this._event) {
          this._event = value.event.seq;
          this.status.set(value.event.key);
        }
      }
      if (value?.models) this.models.set(value.models);
      if (value?.sample) this.sample.set(value.sample.summary);
      if (action === 'login' || action === 'gmailLogin') this.status.set('browser');
      return true;
    } catch {
      this.error.set('unavailable');
      return false;
    } finally {
      this.busy.set(false);
    }
  }
}
