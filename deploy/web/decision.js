// Only whole utterances can authorize a change. "Yes, but move it" is a new turn.
export function decision(text, tool) {
  const words = text
    .toLowerCase()
    .replace(/[’']/gu, "")
    .replace(/[^\p{L}\p{M}\p{N}]+/gu, " ")
    .trim()
    .replace(/^please /, "")
    .replace(/ (please|thanks|thank you)$/, "");
  if (/^avunu kani .+/u.test(words)) return null;
  const choice = classify(words, tool);
  return choice && /[?？]/u.test(text) ? "clarify" : choice;
}

function classify(words, tool) {
  if (
    /^(?:no|nope|no reject it|no reject|nah|no thanks|reject(?: (?:it|that|this|the proposal|proposal|the change|change))?|(?:dont|do not) (?:approve|confirm|book|schedule|do|cancel)(?: it| that| the change)?|discard(?: it| that| the proposal)?|never mind|nevermind|forget it|cancel (?:the )?proposal|vaddu|vaddudu|voddu|vaddhu|kaadu|వద్దు|కాదు|తిరస్కరించు|reject chey(?:yi|andi)?)$/u.test(
      words,
    )
  )
    return "reject";
  if (
    /^(?:i (?:reject|decline)|rejected|declined|not accepted|not approved|i (?:dont|do not) accept)(?: it| that| the proposal)?$/.test(
      words,
    )
  )
    return "reject";
  if (
    /^(?:yes |yeah |okay )?(?:please )?(?:go ahead (?:with it|and (?:do it|proceed))|i agree to (?:it|the proposal)|you have my approval|confirm the proposal|ఆమోదించండి|అంగీకరిస్తాను|sare cheyyi)$/.test(
      words,
    )
  )
    return "approve";
  if (/^cancel(?: it| that| this)?$/.test(words))
    return tool === "cancel_appointment" ? "clarify" : "reject";
  if (/^(?:yes )?(?:book|schedule) (?:it|that)$/.test(words))
    return tool === "book_appointment" ? "approve" : "clarify";
  if (
    /^(?:(?:yes|yeah|ok|okay) )?(?:accepted|approved|confirmed|(?:i )?(?:accept|confirm)|(?:i am|im) (?:approving|accepting|confirming))(?: (?:it|this|that|the change|the proposal))?$/.test(
      words,
    ) ||
    /^(?:accept chey(?:yi|andi)?|(?:nenu )?(?:aa?modisth?unnaa?nu|ang(?:ee|i)karisth?unnaa?nu|oppukuntunnaa?nu)|(?:నేను )?(?:ఆమోదిస్తున్నాను|అంగీకరిస్తున్నాను|ఒప్పుకుంటున్నాను))$/u.test(
      words,
    )
  )
    return "approve";
  if (
    /^(?:(?:yes|yeah|ok|okay) )?(?:(?:i )?approve(?: (?:it|this|that|the thing|the change|change|the proposal|the booking|the meeting))?|confirm(?: (?:it|that|the change|the booking|the meeting))?|go ahead|proceed|do it|approve chey(?:yi|andi)?|confirm chey(?:yi|andi)?|మార్పును ఆమోదించు|ఆమోదించు|maa?rpunu aa?modinchu|aa?modinchu)$|^(?:yes|yeah|yep|avunu|అవును|సరే|sare)$/u.test(
      words,
    )
  )
    return "approve";
  if (
    /^(?:(?:(?:i|im|i am) )?(?:accept(?:ed|ing)?|approv(?:e|ed|ing)|confirm(?:ed|ing)?)|yes|go ahead|avunu)\b/.test(
      words,
    ) &&
    !/\b(?:instead|but|change|make|move|add|remove|actually|rename|call it)\b/.test(
      words,
    )
  )
    return "clarify";
  return null;
}

export function voiceDecision(message, pending, cycle, recovered) {
  const choice = decision(message, pending?.approval.tool);
  if (!pending) return choice === "approve" ? "missing" : null;
  if (recovered || cycle?.proposal !== pending) return "clarify";
  // Gnani returned identical bare transcripts for "Accepted?" and
  // "Accepted." Ask for an explicit command instead of inferring intonation.
  const normalized = message.toLowerCase().replace(/[^\p{L}\p{M}\p{N}]+/gu, " ").trim();
  if (/^(?:accepted|approved|confirmed)$/.test(normalized)) return "clarify";
  if (
    /^(?:angikarinchara|amodinsevadu|sare che|khali ga unte ameodisthanu)$/.test(normalized)
  )
    return "clarify";
  return choice;
}
