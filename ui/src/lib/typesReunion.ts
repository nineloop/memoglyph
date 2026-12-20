const GROUPES_TYPES = [
  { id: 'team', types: ['projet', 'steerco', 'internal_briefing', 'town_hall'] },
  { id: 'presentation', types: ['webinar', 'keynote'] },
  { id: 'interview', types: ['interview', 'entretien_embauche'] },
  { id: 'other', types: ['analyse_sportive', 'generique'] },
] as const

export type TypeReunion = typeof GROUPES_TYPES[number]['types'][number]
export const TYPE_REUNION_DEFAUT: TypeReunion = 'projet'
export { GROUPES_TYPES }

const types = new Set<string>(GROUPES_TYPES.flatMap(({ types }) => [...types]))

export function typeReunionConnu(valeur: unknown): valeur is TypeReunion {
  return typeof valeur === 'string' && types.has(valeur)
}

export function typeDuCompteRendu(meta: Record<string, unknown> | null | undefined): TypeReunion | undefined {
  const pipeline = meta?.pipeline as { template?: { genre?: unknown } } | undefined
  const genre = pipeline?.template?.genre
  return typeReunionConnu(genre) ? genre : undefined
}
