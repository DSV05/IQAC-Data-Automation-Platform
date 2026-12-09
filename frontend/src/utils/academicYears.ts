// Keep historical reporting periods available and include recent intake years.
const latestStart = new Date().getFullYear();
export const academicYears = Array.from({ length: latestStart - 2019 }, (_, index) => {
  const start = latestStart - index;
  return `${start}-${String(start + 1).slice(-2)}`;
});
