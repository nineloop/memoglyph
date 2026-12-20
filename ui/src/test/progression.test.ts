import { describe, expect, it } from 'vitest'
import { traduireEtape } from '../lib/i18n'
import { CATALOGUES } from '../lib/messages'

/**
 * Traduction des étapes de traitement publiées par le backend.
 *
 * Le backend rend un code, des paramètres et un texte anglais de repli. Ce
 * fichier vérifie les deux chemins — celui du code connu, et surtout celui du
 * code INCONNU, qui est le seul à pouvoir transformer une mise à jour de
 * backend en écran vide.
 */
describe('traduireEtape', () => {
  it('traduit un code connu dans la langue demandée', () => {
    const etape = { code: 'step.diarization', params: {}, message: 'Identifying speakers…' }
    expect(traduireEtape('fr', etape)).toBe('Reconnaissance des locuteurs…')
    expect(traduireEtape('en', etape)).toBe('Recognizing speakers…')
  })

  it('interpole les paramètres du backend', () => {
    const etape = {
      code: 'step.profiling',
      params: { model: 'qwen2.5:7b' },
      message: 'Profiling with qwen2.5:7b…',
    }
    expect(traduireEtape('fr', etape)).toBe('Analyse avec qwen2.5:7b…')
    expect(traduireEtape('en', etape)).toBe('Analyzing with qwen2.5:7b…')
  })

  it('dit la pause d\u2019un quota atteint avec son délai, dans les deux langues', () => {
    const etape = { code: 'step.provider.quota.pause', params: { delay_s: 40 }, message: 'Provider quota reached, resuming in 40 s…' }
    expect(traduireEtape('fr', etape)).toBe('Quota du fournisseur : reprise dans 40 s…')
    expect(traduireEtape('en', etape)).toBe('Provider quota: resuming in 40 s…')
  })

  it('dit la langue reconnue ou celle du compte avec le nom localisé', () => {
    const etape = { code: 'step.language.cohereRecognised', params: { language: 'fr' }, message: '' }
    expect(traduireEtape('fr', etape)).toBe('Français, reconnu sur la première minute de parole')
    expect(traduireEtape('en', etape)).toBe('French, recognised from the first minute of speech')
    const compte = { ...etape, code: 'step.language.insufficientSpeechAccount' }
    expect(traduireEtape('fr', compte)).toBe('Pas assez de parole : français, la langue du compte')
    expect(traduireEtape('en', compte)).toBe('Not enough speech: French, your account language')
  })

  it('rend les états de PREMIER USAGE du modèle (téléchargement / préparation)', () => {
    // La barre ne doit plus paraître figée. Ces états sont ceux
    // affichés dans la ligne d'activité du panneau de traitement (line 610).
    const dl = {
      code: 'step.model.downloading',
      params: { what: 'whisper-large-v3-turbo' },
      message: 'Downloading the whisper-large-v3-turbo model (first use — this can take several minutes)…',
    }
    expect(traduireEtape('fr', dl)).toBe('Téléchargement de Whisper, une seule fois')
    expect(traduireEtape('en', dl)).toBe('Downloading Whisper, once only')

    const prep = {
      code: 'step.model.preparing',
      params: {},
      message: 'Preparing the local model. First use may require downloading several GB.',
    }
    expect(traduireEtape('fr', prep)).toBe(
      'Préparation du modèle local. Le premier usage peut nécessiter le téléchargement de plusieurs Go.')
    expect(traduireEtape('en', prep)).toBe(
      'Preparing the local model. First use may require downloading several GB.')
  })

  it('affiche la taille du téléchargement Cohere en gigaoctets dans les deux langues', () => {
    const etape = { code: 'step.model.cohereDownloading', params: { size: 2570 }, message: '' }
    expect(traduireEtape('fr', etape)).toBe('Téléchargement de Cohere, une seule fois (2,6 Go)')
    expect(traduireEtape('en', etape)).toBe('Downloading Cohere, once only (2.6 GB)')
  })

  it('décrit les deux portées de l’écoute et la seconde écoute en français et en anglais', () => {
    const textes = [
      ['listeningParts', "Langue : écoute de trois passages de l’enregistrement", 'Language: listening to three parts of the recording'],
      ['listeningWhole', "Langue : écoute de tout l’enregistrement", 'Language: listening to the whole recording'],
      ['listeningCloser', 'Langue : seconde écoute, plus attentive', 'Language: second, closer listen'],
      ['recognisedParts', 'Français, reconnu sur trois passages', 'French, recognised from three parts'],
      ['recognisedWhole', "Français, reconnu sur tout l’enregistrement", 'French, recognised from the whole recording'],
    ]
    for (const [code, fr, en] of textes) {
      const etape = { code: `step.language.${code}`, params: { language: 'fr' }, message: '' }
      expect(traduireEtape('fr', etape)).toBe(fr)
      expect(traduireEtape('en', etape)).toBe(en)
    }
  })

  it('affiche la taille du détecteur en Mo ou en Go dans les deux langues', () => {
    const etape = { code: 'step.model.languageDetectorDownloading', params: { size: 144 }, message: '' }
    expect(traduireEtape('fr', etape)).toBe('Téléchargement du détecteur de langue, une seule fois (144 Mo)')
    expect(traduireEtape('en', etape)).toBe('Downloading the language detector, once only (144 MB)')
    const grand = { ...etape, params: { size: 1450 } }
    expect(traduireEtape('fr', grand)).toBe('Téléchargement du détecteur de langue, une seule fois (1,5 Go)')
    expect(traduireEtape('en', grand)).toBe('Downloading the language detector, once only (1.5 GB)')
  })

  it('rend le repli anglais du backend quand le code est INCONNU', () => {
    // Un backend plus récent émet un code que cette interface ignore. Afficher
    // un vide ou la clé brute ferait passer une mise à jour pour une panne.
    const etape = {
      code: 'step.futur.inconnu',
      params: {},
      message: 'Doing something new…',
    }
    expect(traduireEtape('fr', etape)).toBe('Doing something new…')
    expect(traduireEtape('en', etape)).toBe('Doing something new…')
  })

  it('rend le message tel quel quand il n’y a pas de code', () => {
    // Message d'exception ou texte d'une dépendance : pas de code stable.
    const etape = { code: null, params: {}, message: 'MemoryError: out of memory' }
    expect(traduireEtape('fr', etape)).toBe('MemoryError: out of memory')
  })

  it('ne laisse aucun paramètre non substitué dans les deux langues', () => {
    // `translate` laisse `{nom}` VISIBLE quand un paramètre manque — par
    // conception. Ce test vérifie que les gabarits FR et EN attendent les
    // MÊMES paramètres : un `{model}` oublié côté français serait un trou que
    // seul un écran en français révélerait.
    const cas: { code: string; params: Record<string, string | number> }[] = [
      { code: 'step.profiling', params: { model: 'm' } },
      { code: 'step.transcription', params: { engine: 'whisper' } },
      { code: 'step.upload', params: { provider: 'Mistral' } },
      { code: 'step.model.loading', params: { what: 'embedding' } },
      { code: 'step.model.downloading', params: { what: 'whisper-large-v3-turbo' } },
      { code: 'step.model.preparing', params: {} },
      { code: 'step.diarization.done', params: { count: 3 } },
      { code: 'warn.report.failed', params: { error: 'boom' } },
      { code: 'step.done', params: { name: 'x.md' } },
      { code: 'step.transcription.whisper', params: { language: 'fr' } },
      { code: 'step.transcription.chunk', params: { done: 1, total: 2 } },
      { code: 'step.upload.compressed', params: { before_mb: 120, after_mb: 30 } },
    ]
    for (const { code, params } of cas) {
      for (const lang of ['fr', 'en'] as const) {
        const rendu = traduireEtape(lang, { code, params, message: 'repli' })
        expect(rendu, `${lang} / ${code}`).not.toMatch(/\{\w+\}/)
      }
    }
  })

  it('couvre en français tous les codes que le backend sait émettre', () => {
    // La liste est celle de `core/messages.py`. Elle est recopiée ici parce que
    // rien ne relie les deux langages : un code ajouté côté Python sans clé
    // côté interface s'afficherait en anglais, en silence. Ce test le dit.
    const CODES_BACKEND = [
      'step.audio.prepare',
      'step.audio.ready',
      'step.diarization',
      'step.voiceprints.after_native_diarization',
      'step.profiling',
      'step.markdown',
      'step.report',
      'warn.report.failed',
      'step.done',
      'step.transcription',
      'step.upload',
      'step.model.loading',
      'step.model.downloading',
      'step.model.cohereDownloading',
      'step.model.languageDetectorDownloading',
      'step.model.preparing',
      'step.diarization.done',
      'step.transcription.whisper',
      'step.transcription.chunk',
      'step.transcription.done',
      'step.language.speech',
      'step.language.account',
      'step.language.unconfirmed',
      'step.language.listeningParts',
      'step.language.listeningWhole',
      'step.language.listeningCloser',
      'step.language.recognisedParts',
      'step.language.recognisedWhole',
      'step.language.cohereAccount',
      'step.language.insufficientSpeech',
      'step.language.insufficientSpeechAccount',
      'step.transcription.cohereUnavailable',
      'step.transcription.cohereUnsupportedLanguage',
      'step.upload.mistral',
      'step.upload.compressed',
      'step.upload.mistral.retry',
      'step.upload.mistral.pause',
      'step.provider.quota.pause',
      'step.segments.format',
      'step.transcription.mistral.done',
      'step.diarization.loading',
      'step.diarization.analyzing',
      'step.profiling.running',
      'step.profiling.done',
      'step.profiling.warmup',
      'step.report.chunks',
      'step.report.classify',
      'step.report.extract',
      'step.report.organize',
      'step.report.write',
    ]
    const manquants = CODES_BACKEND.filter((c) => !(`job.${c}` in CATALOGUES.fr))
    expect(manquants).toEqual([])
  })
})
