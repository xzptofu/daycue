import { DaycueContextComponent } from './daycue-context.component';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  OnInit,
  signal,
} from '@angular/core';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { DecimalPipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { MatDialog } from '@angular/material/dialog';
import { TranslatePipe } from '@ngx-translate/core';
import { firstValueFrom } from 'rxjs';
import { DaycueService, Source, Suggestion, taskIdForMail } from './daycue.service';
import { PluginBridgeService } from '../../plugins/plugin-bridge.service';
import { DateService } from '../../core/date/date.service';
import { OperationWriteFlushService } from '../../op-log/sync/operation-write-flush.service';
import { INBOX_PROJECT_ID } from '../../util/get-project-display-title.util';
import { DialogPromptComponent } from '../../ui/dialog-prompt/dialog-prompt.component';
import { DialogConfirmComponent } from '../../ui/dialog-confirm/dialog-confirm.component';

@Component({
  selector: 'daycue-page',
  templateUrl: './daycue-page.component.html',
  styleUrls: ['./daycue-page.component.scss'],
  imports: [
    DaycueContextComponent,
    DecimalPipe,
    MatButton,
    MatIcon,
    FormsModule,
    TranslatePipe,
    RouterLink,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class DaycuePageComponent implements OnInit {
  readonly dc = inject(DaycueService);
  private readonly _dialog = inject(MatDialog);
  private readonly _bridge = inject(PluginBridgeService);
  private readonly _date = inject(DateService);
  private readonly _flush = inject(OperationWriteFlushService);
  readonly tab = signal(
    inject(ActivatedRoute).snapshot.queryParamMap.get('tab') === 'settings' ||
      this.dc.source() === 'off'
      ? 'integrations'
      : 'pending',
  );
  readonly search = signal('');
  readonly box = signal('');
  readonly approving = signal(false);
  readonly result = signal('');

  original(m: Suggestion): string {
    return (
      'https://mail.google.com/mail/u/?authuser=' +
      encodeURIComponent(m.address) +
      '#all/' +
      encodeURIComponent(m.thread)
    );
  }
  switchMode(mode: Source): void {
    this.account = '';
    this.consent = false;
    this.result.set('');
    this.selected.clear();
    this.blocked = {};
    void this.dc.select(mode);
  }
  saveMailbox(uid: string, enabled: boolean, blocked: string[]): void {
    void this.dc.run('gmailSave', {
      uid,
      enabled,
      blocked: this.blocked[uid] ?? blocked.join(','),
    });
  }
  readonly tabs = ['pending', 'allMail', 'pipeline', 'integrations'];
  readonly filtered = computed(() => {
    const q = this.search().trim().toLowerCase();
    return (this.tab() === 'pending' ? this.dc.pending() : this.dc.mails()).filter(
      (m) =>
        (!this.box() || this.box() === m.address) &&
        (!q ||
          [m.sender, m.title, m.subject, m.summary].join(' ').toLowerCase().includes(q)),
    );
  });
  readonly queuedCount = computed(
    () => this.dc.mails().filter((m) => !this.idle(m)).length,
  );
  readonly coverage = computed(() => {
    const list = this.dc
      .mails()
      .filter((m) => m.stamp.startsWith(this.dc.data()?.today || '') && m.eligible);
    const done = list.filter((m) => m.job.status === 'done').length;
    return { done, total: list.length };
  });
  enqueued = 0;
  minutes?: number;
  automatic?: boolean;
  effort = '';
  account = '';
  idle(m: Suggestion): boolean {
    return !['queued', 'running', 'retrying'].includes(m.job.status);
  }
  efforts(): string[] {
    return this.dc.models().find((m) => m.id === this.model)?.efforts || [];
  }
  resetEffort(): void {
    const saved = this.dc.data()?.selection;
    const preferred =
      saved?.uid === this.account && saved?.model === this.model ? saved.effort : '';
    const options = this.efforts();
    const fallback =
      this.model === 'gpt-6.1-terra'
        ? 'low'
        : this.dc.models().find((m) => m.id === this.model)?.default;
    this.effort =
      [preferred, fallback, ...options].find((v) => !!v && options.includes(v)) || '';
    this.consent = false;
    this.dc.sample.set('');
  }
  eligible(scope: string): Suggestion[] {
    return this.dc
      .mails()
      .filter(
        (m) =>
          this.idle(m) &&
          m.eligible &&
          (scope === 'retry'
            ? m.job.status === 'failed'
            : m.stamp.startsWith(this.dc.data()?.today || '') &&
              m.method !== 'chatgpt' &&
              m.job.status !== 'failed'),
      );
  }
  async enqueue(scope: 'remaining' | 'retry'): Promise<void> {
    const ids = this.eligible(scope).map((m) => m.id);
    if (!ids.length) return;
    const confirm = await firstValueFrom(
      this._dialog
        .open(DialogConfirmComponent, {
          data: {
            message: 'DAYCUE.queueConsent',
            translateParams: { count: ids.length },
          },
        })
        .afterClosed(),
    );
    if (confirm === true && (await this.dc.run('queue', { scope, ids, confirm: true }))) {
      this.enqueued = this.dc.data()?.enqueued ?? 0;
      this.result.set('queuedNow');
    }
  }
  async saveSchedule(): Promise<void> {
    const pipeline = this.dc.data()?.pipeline;
    if (
      pipeline &&
      (await this.dc.run('settings', {
        minutes: this.minutes ?? pipeline.minutes,
        automatic: this.automatic ?? pipeline.automatic,
      }))
    ) {
      this.result.set('scheduleSaved');
    }
  }
  model = '';
  selected = new Set<string>();
  blocked: Record<string, string> = {};
  consent = false;
  ngOnInit(): void {
    this.dc.start();
    this.dc.models.set([]);
  }
  async decide(m: Suggestion, state: string): Promise<void> {
    await this.dc.run('decision', { id: m.id, state });
  }
  async accept(m: Suggestion): Promise<void> {
    if (this.approving() || this.dc.busy() || m.state !== 'pending') return;
    this.approving.set(true);
    this.result.set('');
    try {
      const entered = await firstValueFrom(
        this._dialog
          .open(DialogPromptComponent, {
            data: {
              message: 'DAYCUE.approval',
              placeholder: 'DAYCUE.taskTitle',
              txtValue: m.title,
              saveTxt: 'DAYCUE.confirm',
              maxLength: 160,
              requireNonBlank: true,
            },
          })
          .afterClosed(),
      );
      if (typeof entered !== 'string' || !entered.trim() || entered.length > 160) return;
      if (!this.dc.pending().some((row) => row.id === m.id)) return;
      const id = await this._bridge.addTask({
        id: taskIdForMail(m.id),
        title: entered.trim(),
        projectId: INBOX_PROJECT_ID,
        dueDay: this._date.todayStr(),
        isIgnoreShortSyntax: true,
      });
      if (id !== taskIdForMail(m.id)) throw new Error('Task ID mismatch');
      await this._flush.flushPendingWrites();
      if (!(await this.dc.run('decision', { id: m.id, state: 'added' }))) {
        this.result.set('checkToday');
      } else this.result.set('taskAdded');
    } catch {
      this.result.set('checkToday');
    } finally {
      this.approving.set(false);
    }
  }
  async remove(uid: string): Promise<void> {
    const ok = await firstValueFrom(
      this._dialog
        .open(DialogConfirmComponent, { data: { message: 'DAYCUE.removeInfo' } })
        .afterClosed(),
    );
    if (ok) await this.dc.run('gmailRemove', { uid });
  }
  choose(id: string, checked: boolean): void {
    if (checked) this.selected.add(id);
    else this.selected.delete(id);
    this.consent = false;
  }
  async getModels(uid: string): Promise<void> {
    this.dc.models.set([]);
    this.dc.sample.set('');
    this.account = uid;
    this.model = '';
    this.consent = false;
    this.selected = new Set(this.dc.data()?.selection.mailboxes || []);
    if (await this.dc.run('models', { uid })) {
      const saved = this.dc.data()?.selection;
      const models = this.dc.models();
      this.model =
        models.find((m) => saved?.uid === uid && m.id === saved?.model)?.id ??
        models.find((m) => m.id === 'gpt-6.1-terra')?.id ??
        models[0]?.id ??
        '';
      this.resetEffort();
    }
  }
  async configure(test: boolean): Promise<void> {
    const ok = await this.dc.run(test ? 'test' : 'provider', {
      provider: 'chatgpt',
      uid: this.account,
      model: this.model,
      effort: this.effort,
      confirm: test,
      consent: this.consent,
      mailboxes: [...this.selected],
    });
    if (ok && !test) {
      this.dc.status.set('applied');
      this.consent = false;
    }
  }
}
