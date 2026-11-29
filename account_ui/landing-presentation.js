/* Progressive presentation only: no searches, cookies, storage or contact reads. */
'use strict';
(() => {
  function mount() {
    const hero=document.getElementById('rec1989562831');
    if(!hero || hero.querySelector('.pt-hero'))return;
    const make=(tag,cls,value)=>{const el=document.createElement(tag);el.className=cls;el.textContent=value;return el;};
    const link=(label,href,cls)=>{const el=make('a',cls,label);el.href=href;return el;};
    const frame=make('section','pt-hero pt-frame','');frame.setAttribute('aria-labelledby','pt-hero-title');
    const copy=make('div','pt-hero-copy','');
    const heading=make('h1','','Ваш цифровой след.\nТеперь понятнее.');heading.id='pt-hero-title';
    copy.append(make('span','pt-kicker','PRIVETEK · КОНТРОЛЬ ЦИФРОВОГО СЛЕДА'),heading,
      make('p','pt-lead','Публичные профили и сведения об утечках из подключённых источников. Разберите находки и выберите, что делать дальше.'));
    const ctas=make('div','pt-actions','');ctas.append(link('Начать проверку →','#rec2008423781','pt-button pt-primary'),link('Посмотреть пример ↗','https://lk.privetek.ru/demo','pt-button pt-secondary'));
    copy.append(ctas,make('p','pt-note','Поиск запускается после подтверждения email и согласия. Совпадение профиля не доказывает его принадлежность.'));
    const preview=make('aside','pt-preview','');preview.setAttribute('aria-label','Вымышленный пример результата');
    preview.append(make('span','pt-example-label','ВЫМЫШЛЕННЫЙ ПРИМЕР'),make('h2','','Из находок — в план действий'));
    const stats=make('div','pt-preview-stats','');
    for(const [n,label] of [['2','проверки с находками'],['1','проверка недоступна']]){const cell=make('div','','');cell.append(make('strong','',n),make('span','',label));stats.append(cell);}preview.append(stats);
    for(const [icon,title,note] of [['↗','Публичный профиль','Сначала сверьте его со своим аккаунтом'],['◷','Источник не ответил','Недоступность — не отсутствие данных'],['✓','Следующие шаги','Сохраняйте выполненные действия в ЛК']]){
      const row=make('div','pt-preview-row',''),body=make('div','','');body.append(make('strong','',title),make('p','',note));row.append(make('span','pt-preview-icon',icon),body);preview.append(row);
    }
    preview.append(link('Разобрать пример →','https://lk.privetek.ru/demo','pt-preview-link'),make('p','pt-note','Демонстрация, а не результат вашего поиска.'));
    frame.append(copy,preview);
    const benefits=make('div','pt-benefits pt-frame','');
    for(const [n,title,description] of [['01','Понятный разбор','Находки отдельно от возможных совпадений и ограничений.'],['02','Отчёт под рукой','PDF и история проверок в личном кабинете.'],['03','План действий','Рекомендации по находкам и сохранённые отметки выполнения.']]){
      const card=make('article','','');card.append(make('span','pt-kicker',n),make('h2','',title),make('p','',description));benefits.append(card);
    }
    hero.append(frame,benefits);hero.classList.add('pt-modern-hero');
    const about=document.querySelector('#rec2015799811 .t889__title');if(about)about.textContent='От результатов — к решениям';
    const footer=document.getElementById('rec2008149781');
    if(footer && !footer.querySelector('.pt-footer')){
      const content=make('footer','pt-footer pt-frame',''),brand=make('div','','');brand.append(make('strong','pt-wordmark','PriveTek'),make('p','','Понимать свой цифровой след. Действовать осознанно.'));
      const nav=make('nav','','');nav.setAttribute('aria-label','Полезные ссылки');
      nav.append(link('Личный кабинет','https://lk.privetek.ru/account',''),link('Пример проверки','https://lk.privetek.ru/demo',''),link('Источники и ограничения','https://github.com/sincl1t/PriveTek/blob/main/SOURCES.md',''),link('Политика конфиденциальности','https://privetek.ru/page137765066.html',''));
      content.append(brand,nav,make('small','','© PriveTek · Пилотный доступ. Платные источники и автоматический мониторинг пока не включены.'));
      footer.append(content);footer.classList.add('pt-modern-footer');
    }
    document.body.classList.add('pt-modern');
  }
  if(document.readyState==='loading'){
    document.addEventListener('readystatechange',()=>{if(document.readyState!=='loading')mount();});
    document.addEventListener('DOMContentLoaded',mount,{once:true});
  }else mount();
})();
