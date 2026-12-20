// Only whole utterances can authorize a change. "Yes, but move it" is a new turn.
export function decision(text, tool) {
  const words = text
    .toLowerCase()
    .replace(/[’']/gu, "")
    .replace(/[^\p{L}\p{M}\p{N}]+/gu, " ")
    .trim()
    .replace(/^please /, "")
    .replace(/ (please|thanks|thank you)$/, "");
  if (
    /^(?:no|nope|no reject it|no reject|nah|no thanks|reject(?: (?:it|that|this|the proposal|proposal|the change|change))?|(?:dont|do not) (?:approve|confirm|book|schedule|do|cancel)(?: it| that| the change)?|discard(?: it| that| the proposal)?|never mind|nevermind|forget it|cancel (?:the )?proposal|vaddu|voddu|vaddhu|kaadu|వద్దు|కాదు|తిరస్కరించు|reject chey(?:yi|andi)?)$/u.test(
      words,
    )
  )
    return "reject";
  if (/^cancel(?: it| that| this)?$/.test(words))
    return tool === "cancel_appointment" ? "clarify" : "reject";
  if (/^(?:yes )?(?:book|schedule) (?:it|that)$/.test(words))
    return tool === "book_appointment" ? "approve" : "clarify";
  if (
    /^(?:(?:yes|yeah|ok|okay) )?(?:(?:i )?approve(?: (?:it|this|that|the thing|the change|change|the proposal|the booking|the meeting))?|confirm(?: (?:it|that|the change|the booking|the meeting))?|go ahead|proceed|do it|approve chey(?:yi|andi)?|confirm chey(?:yi|andi)?|మార్పును ఆమోదించు|ఆమోదించు|maa?rpunu aa?modinchu|aa?modinchu)$|^(?:yes|yeah|yep|avunu|అవును|సరే|sare)$/u.test(
      words,
    )
  )
    return "approve";
  if (
    /^(?:approved|yes|confirm|approve|go ahead|avunu)\b/.test(words) &&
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
  return choice;
}
