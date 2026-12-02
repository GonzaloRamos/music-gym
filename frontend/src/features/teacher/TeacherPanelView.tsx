/**
 * Music Gym — Teacher Panel (Ley 25.326 Health Semaphore ONLY — ZERO raw pain numbers!)
 * - Priority alerts (health > adherence > plateau)
 * - Assign tenant routines to tenant students (POST /v1/assignments)
 * - Student adherence table with visual progress bars & health semaphore ONLY (green/amber/red)
 * - CSV export
 */

import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Download,
  GraduationCap,
  Lock,
  Send,
  ShieldAlert,
  TrendingDown,
} from 'lucide-react';
import { apiClient } from '../../api/client';
import { HealthSemaphoreBadge } from '../../components/StatusBadges';
import { useApp } from '../../state/AppContext';
import type { AssignmentItem, TeacherProgressResponse } from '../../types/api';

const OFFLINE_TEACHER_DATA: TeacherProgressResponse = {
  average_adherence_pct: 68,
  alerts: [
    {
      severity: 'health',
      kind: 'health_guardrail',
      student_id: '22222222-2222-4222-8222-222222222201',
      student_name: 'Lucía Fernández',
      message: 'Semáforo de salud en precaución (alta intensidad pausada por regla determinística).',
    },
  ],
  students: [
    {
      student_id: '22222222-2222-4222-8222-222222222201',
      display_name: 'Lucía Fernández',
      routine_title: 'Técnica Total 30',
      adherence_7d_pct: 80,
      sessions_7d: 4,
      weekly_goal: 5,
      trend: 'alternada +3%',
      pain_semaphore: 'green',
    },
  ],
};

export const TeacherPanelView: React.FC = () => {
  const { user, routines, activeRoutine, backendConnected } = useApp();

  const [data, setData] = useState<TeacherProgressResponse>(OFFLINE_TEACHER_DATA);
  const [assignments, setAssignments] = useState<AssignmentItem[]>([]);
  const [selectedStudentId, setSelectedStudentId] = useState<string>('');
  const [selectedRoutineId, setSelectedRoutineId] = useState<string>(activeRoutine.id);
  const [dueDate, setDueDate] = useState<string>('');
  const [notes, setNotes] = useState<string>('Enfocá la etapa lenta en púa relajada.');
  const [assignBusy, setAssignBusy] = useState<boolean>(false);
  const [assignMessage, setAssignMessage] = useState<string | null>(null);
  const [filterMode, setFilterMode] = useState<'all' | 'alerts' | 'low'>('all');

  const isTeacherRole =
    user.role === 'teacher' || user.role === 'school_admin' || user.role === 'platform_admin';

  const refreshTeacher = async () => {
    if (!backendConnected || !isTeacherRole) return;
    try {
      const [prog, asg] = await Promise.all([
        apiClient.getTeacherStudentsProgress(),
        apiClient.listAssignments(),
      ]);
      setData(prog);
      setAssignments(asg.items);
      if (prog.students.length > 0 && !selectedStudentId) {
        setSelectedStudentId(prog.students[0].student_id);
      }
    } catch {
      // keep fallback if user lacks teacher role
    }
  };

  useEffect(() => {
    void refreshTeacher();
  }, [backendConnected, user.user_id, user.role]);

  const handleAssign = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedStudentId || !selectedRoutineId) return;
    setAssignBusy(true);
    setAssignMessage(null);

    try {
      const detail = await apiClient.getRoutine(selectedRoutineId);
      const created = await apiClient.createAssignment({
        routine_version_id: detail.version_id,
        student_id: selectedStudentId,
        due_date: dueDate || null,
        notes: notes.trim(),
      });
      setAssignments((prev) => [created, ...prev]);
      setAssignMessage(
        `Rutina "${created.routine_title}" asignada a ${created.student_name}. Sus tempos se calculan sobre su propio perfil.`
      );
    } catch (err) {
      setAssignMessage(err instanceof Error ? err.message : 'No se pudo crear la asignación.');
    } finally {
      setAssignBusy(false);
    }
  };

  const handleExportCsv = () => {
    const header = 'Alumno,Rutina,Adherencia_7d_pct,Sesiones_7d,Meta_Semanal,Tendencia,Semaforo_Salud\n';
    const rows = data.students
      .map(
        (s) =>
          `"${s.display_name}","${s.routine_title}",${s.adherence_7d_pct},${s.sessions_7d},${s.weekly_goal},"${s.trend}",${s.pain_semaphore}`
      )
      .join('\n');
    const blob = new Blob([header + rows], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'music-gym-adherencia-alumnos.csv';
    a.click();
    URL.revokeObjectURL(url);
  };

  const visibleStudents = data.students.filter((s) => {
    if (filterMode === 'alerts') return s.pain_semaphore !== 'green';
    if (filterMode === 'low') return s.adherence_7d_pct < 70;
    return true;
  });

  const sortedAlerts = [...data.alerts].sort((a, b) => {
    const rank = { health: 0, adherence: 1, plateau: 2 };
    return rank[a.severity] - rank[b.severity];
  });

  return (
    <div className="stack">
      {/* Header */}
      <section className="card">
        <div className="row-between">
          <div>
            <h1 className="card-title" style={{ fontSize: '1.25rem' }}>
              <GraduationCap size={21} aria-hidden="true" />
              Panel Docente · {user.display_name} ({user.tenant_name})
            </h1>
            <p style={{ margin: '0.25rem 0 0', fontSize: '0.86rem', color: 'var(--muted)' }}>
              Aislamiento multi-tenant estricto (PostgreSQL RLS) · Solo alumnos de tu estudio.
            </p>
          </div>
          <div className="row">
            <span className="badge badge-petrol mono">
              Adherencia media 7 días: {Math.round(data.average_adherence_pct)}%
            </span>
            <button type="button" className="btn btn-sm" onClick={handleExportCsv}>
              <Download size={15} aria-hidden="true" />
              Exportar CSV
            </button>
          </div>
        </div>

        {/* Ley 25.326 Privacy Guarantee */}
        <div className="callout human" style={{ marginTop: '0.85rem' }}>
          <strong className="row" style={{ gap: '0.4rem' }}>
            <Lock size={15} aria-hidden="true" />
            Privacidad Ley 25.326 · Semáforo de salud únicamente
          </strong>
          <div style={{ fontSize: '0.84rem', marginTop: '0.2rem' }}>
            Esta vista muestra exclusivamente el semáforo operativo (<strong>Verde / Ámbar / Rojo</strong>) para decidir ajustes pedagógicos. Nunca expone puntajes numéricos clínicos de dolor del alumno.
          </div>
        </div>
      </section>

      {/* Priority Alerts */}
      {sortedAlerts.length > 0 && (
        <section className="card stack" aria-label="Alertas pedagógicas y de salud">
          <div className="card-header">
            <h2 className="card-title">Alertas priorizadas ({sortedAlerts.length})</h2>
            <span style={{ fontSize: '0.8rem', color: 'var(--muted)' }}>
              Orden: salud &gt; adherencia &gt; estancamiento
            </span>
          </div>
          {sortedAlerts.map((al, idx) => (
            <div
              key={`${al.student_id}-${idx}`}
              className={`callout ${al.severity === 'health' ? 'danger' : al.severity === 'adherence' ? 'warn' : ''}`}
            >
              <div className="row-between">
                <strong className="row" style={{ gap: '0.4rem' }}>
                  {al.severity === 'health' ? (
                    <ShieldAlert size={16} aria-hidden="true" />
                  ) : al.severity === 'adherence' ? (
                    <AlertTriangle size={16} aria-hidden="true" />
                  ) : (
                    <TrendingDown size={16} aria-hidden="true" />
                  )}
                  {al.student_name}
                </strong>
                <span className="badge badge-petrol">{al.severity.toUpperCase()}</span>
              </div>
              <p style={{ margin: '0.25rem 0 0', fontSize: '0.88rem' }}>{al.message}</p>
            </div>
          ))}
        </section>
      )}

      {/* Student Adherence & Health Semaphore Table */}
      <section className="card stack" aria-label="Tabla de adherencia de alumnos">
        <div className="card-header">
          <h2 className="card-title">Seguimiento de alumnos (7 días)</h2>
          <div className="row">
            <button
              type="button"
              className={`btn btn-sm ${filterMode === 'all' ? 'btn-primary' : ''}`}
              onClick={() => setFilterMode('all')}
            >
              Todos ({data.students.length})
            </button>
            <button
              type="button"
              className={`btn btn-sm ${filterMode === 'alerts' ? 'btn-primary' : ''}`}
              onClick={() => setFilterMode('alerts')}
            >
              Con alerta salud
            </button>
            <button
              type="button"
              className={`btn btn-sm ${filterMode === 'low' ? 'btn-primary' : ''}`}
              onClick={() => setFilterMode('low')}
            >
              Baja adherencia (&lt;70%)
            </button>
          </div>
        </div>

        <div className="table-wrap">
          <table className="data-table" data-testid="teacher-students-table">
            <thead>
              <tr>
                <th>Alumno</th>
                <th>Rutina asignada</th>
                <th>Adherencia 7 d</th>
                <th>Sesiones</th>
                <th>Tendencia</th>
                <th>Semáforo de salud</th>
              </tr>
            </thead>
            <tbody>
              {visibleStudents.map((s) => (
                <tr key={s.student_id}>
                  <td>
                    <strong>{s.display_name}</strong>
                  </td>
                  <td>{s.routine_title}</td>
                  <td style={{ minWidth: 160 }}>
                    <div className="row" style={{ gap: '0.5rem' }}>
                      <div className="progress-track" style={{ width: 90 }}>
                        <div
                          className={`progress-fill ${s.adherence_7d_pct >= 70 ? 'det' : 'warn'}`}
                          style={{ width: `${Math.min(100, s.adherence_7d_pct)}%` }}
                        />
                      </div>
                      <span className="mono">{Math.round(s.adherence_7d_pct)}%</span>
                    </div>
                  </td>
                  <td className="mono">
                    {s.sessions_7d}/{s.weekly_goal}
                  </td>
                  <td>{s.trend}</td>
                  <td>
                    <HealthSemaphoreBadge semaphore={s.pain_semaphore} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Assign Routine to Student */}
      <section className="card stack" aria-label="Asignar rutina a alumno">
        <div className="card-header">
          <h2 className="card-title">Asignar rutina del catálogo / estudio</h2>
          <span style={{ fontSize: '0.82rem', color: 'var(--muted)' }}>
            Cada alumno recibe BPM calculados automáticamente sobre su perfil limpio
          </span>
        </div>

        <form onSubmit={(e) => void handleAssign(e)} className="grid-2">
          <div className="field">
            <label htmlFor="asg-student">Alumno</label>
            <select
              id="asg-student"
              className="select"
              value={selectedStudentId}
              onChange={(e) => setSelectedStudentId(e.target.value)}
            >
              {data.students.map((s) => (
                <option key={s.student_id} value={s.student_id}>
                  {s.display_name}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label htmlFor="asg-routine">Rutina</label>
            <select
              id="asg-routine"
              className="select"
              value={selectedRoutineId}
              onChange={(e) => setSelectedRoutineId(e.target.value)}
            >
              {routines.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.title} ({Math.round(r.total_seconds / 60)} min)
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label htmlFor="asg-due">Fecha objetivo (opcional)</label>
            <input
              id="asg-due"
              type="date"
              className="input"
              value={dueDate}
              onChange={(e) => setDueDate(e.target.value)}
            />
          </div>

          <div className="field">
            <label htmlFor="asg-notes">Indicaciones pedagógicas</label>
            <input
              id="asg-notes"
              type="text"
              className="input"
              maxLength={280}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
            />
          </div>

          <div style={{ gridColumn: '1 / -1' }} className="row-between">
            {assignMessage ? (
              <span style={{ color: 'var(--det-green-ink)', fontWeight: 700 }}>{assignMessage}</span>
            ) : (
              <span style={{ fontSize: '0.82rem', color: 'var(--muted)' }}>
                Asignaciones activas registradas: {assignments.length}
              </span>
            )}
            <button type="submit" className="btn btn-primary" disabled={assignBusy || !selectedStudentId}>
              <Send size={15} aria-hidden="true" />
              {assignBusy ? 'Asignando…' : 'Asignar rutina'}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
};
