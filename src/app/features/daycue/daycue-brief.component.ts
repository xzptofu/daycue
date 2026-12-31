import { ChangeDetectionStrategy, Component, inject, OnInit } from '@angular/core';
import { RouterLink } from '@angular/router';
import { MatIcon } from '@angular/material/icon';
import { TranslatePipe } from '@ngx-translate/core';
import { DaycueService } from './daycue.service';

@Component({
  selector: 'daycue-brief',
  imports: [MatIcon, RouterLink, TranslatePipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: ` @if (dc.visible() && dc.source() !== 'off' && dc.data()) {
    <section>
      <button
        type="button"
        (click)="dc.toggleBrief()"
        [attr.aria-expanded]="dc.expanded()"
      >
        <mat-icon>mark_email_unread</mat-icon>
        <strong>{{ 'DAYCUE.brief' | translate }}</strong>
        <span
          >{{ dc.received() }} {{ 'DAYCUE.received' | translate }} ·
          {{ dc.pending().length }} {{ 'DAYCUE.pending' | translate }}</span
        >
        <mat-icon>{{ dc.expanded() ? 'expand_less' : 'expand_more' }}</mat-icon>
      </button>
      @if (dc.expanded()) {
        @for (mail of dc.pending().slice(0, 3); track mail.id) {
          <a routerLink="/daycue">{{ mail.title }}</a>
        }
        <a
          routerLink="/daycue"
          class="more"
          >{{ 'DAYCUE.assistant' | translate }} →</a
        >
      }
    </section>
  }`,
  styles: [
    `
      :host {
        display: block;
        padding-bottom: 0;
      }
      :host(:empty) {
        display: none;
      }
      section {
        margin: var(--s) 0 var(--s2);
        border: 1px solid var(--divider);
        border-radius: var(--radius-lg);
        background: var(--card-bg);
        overflow: hidden;
      }
      button,
      a {
        display: flex;
        align-items: center;
        gap: var(--s);
        padding: var(--s) var(--s2);
        color: inherit;
        font: inherit;
        text-align: start;
        overflow-wrap: anywhere;
      }
      button {
        border: none;
        background: none;
        cursor: pointer;
        width: 100%;
      }
      mat-icon,
      .more {
        color: var(--brand);
      }
      span {
        margin-inline-start: auto;
        color: var(--text-color-muted);
        font-size: 0.9em;
      }
    `,
  ],
})
export class DaycueBriefComponent implements OnInit {
  readonly dc = inject(DaycueService);
  ngOnInit(): void {
    this.dc.start();
  }
}
