/* Normalize legacy display metadata without changing quotes or identifiers. */
(function(root){
 const sectors = {"\u79d1\u6280": "Technology", "\u533b\u7597": "Healthcare", "\u5de5\u4e1a": "Industrials", "\u80fd\u6e90": "Energy", "\u91d1\u878d": "Financials", "\u57fa\u7840\u6750\u6599": "Materials", "\u901a\u4fe1": "Communication Services", "\u6d88\u8d39\u5468\u671f": "Consumer Discretionary", "\u6d88\u8d39\u9632\u5fa1": "Consumer Staples", "\u516c\u7528\u4e8b\u4e1a": "Utilities", "\u623f\u5730\u4ea7": "Real Estate", "\u672a\u77e5": "Unknown"};
 function label(value){
  if(typeof value !== 'string') return value;
  return sectors[value] || value.replace(/IWM(?:\u5b8c\u6574\u6301\u4ed3)?\u8fd1\u4f3c/g,'IWM proxy').replace(/\uff08/g,' (').replace(/\uff09/g,')');
 }
 function data(value){
  if(Array.isArray(value)) return value.map(data);
  if(!value || typeof value !== 'object') return value;
  return Object.fromEntries(Object.entries(value).map(([key,item])=>[key,['s','sector','label'].includes(key)?label(item):data(item)]));
 }
 root.EnglishLabels={label,data};
})(globalThis);
