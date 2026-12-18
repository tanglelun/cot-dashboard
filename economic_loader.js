// Load only the countries in view, using the same histories on all three pages.
const economicRequests = new Map();
async function loadEconomy(code) {
  if (!window.ECONOMIC_DATA.countries.some(country => country.code === code)) {
    throw new Error('Unknown economy');
  }
  if (!economicRequests.has(code)) {
    economicRequests.set(code, fetch('economic_series/' + code + '.json', {cache:'no-cache'})
      .then(response => {
        if (!response.ok) throw new Error('Unable to fetch ' + code);
        return response.json();
      })
      .then(data => data.indicators.map(item => ({...item, ...item.metadata[code]})))
      .catch(error => {
        economicRequests.delete(code);
        throw error;
      }));
  }
  return economicRequests.get(code);
}
