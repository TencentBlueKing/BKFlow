export function compareInputs(rounds, spec, constants, mockLabel) {
  const rows = [];
  if (rounds.some(round => round.mode === 'real')) {
    spec.context.forEach((key) => {
      const values = rounds.map(round => round.inputs[key]);
      rows.push({
        key,
        name: constants[key]?.name || key,
        values,
        changed: values[0] !== values[1],
      });
    });
  }
  if (rounds.some(round => round.mode === 'mock')) {
    const keys = rounds.map(round => round.branchKey);
    rows.push({
      key: 'mock-branch',
      name: mockLabel,
      values: keys.map(key => spec.branches.find(branch => branch.key === key)?.name || key || null),
      changed: keys[0] !== keys[1],
    });
  }
  return rows;
}
